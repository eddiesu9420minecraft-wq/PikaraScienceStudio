# -*- coding: utf-8 -*-
"""gen_music.py - dev-time music library generator for Pikara Science Studio.

A small multi-track synth + sequencer in numpy. Every track is 100 % original,
procedurally composed from a seed and synthesised by this file + synth_core.py.

    python gen_music.py [--only id[,id]] [--jobs N] [--list] [--spectro] [--stats]

Per track it writes (48 kHz stereo AAC, each as [0.5 s pad][content][0.5 s pad]):
    public/assets/library/music/<id>.m4a        loopable body (whole bars)
    public/assets/library/music/<id>.intro.m4a  pickup into body bar 0
    public/assets/library/music/<id>.end.m4a    final chord + ring-out
and the manifest part assets_audio/gen/parts/music.json.

How the seamless loop is built: the whole piece is rendered on ONE linear
timeline  [pre-roll | body | ending+tail].  The pre-roll is a copy of the
events of the last bars of the loop, so when the body starts every reverb /
delay / release tail of "the previous pass" is already ringing: body sample 0
is the exact continuation of body sample N-1. The intro is that same pre-roll
(post-FX) with per-stem fade-in curves that all reach unity at the bar line,
so intro -> body is sample-continuous; the ending simply continues the
timeline after the body, so body -> end carries the spill-over tails.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import sys
import time
import zlib

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import synth_core as sc  # noqa: E402
from synth_core import (SR, TAU, adsr, bp, db, fm, hp, lp, midi_hz, perc, pulse, saw,  # noqa: E402
                        sine, supersaw, sweep_filter, taper, tri)

ROOT = os.path.abspath(os.path.join(HERE, '..', '..'))
OUT_DIR = os.path.join(ROOT, 'public', 'assets', 'library', 'music')
TMP_DIR = os.path.join(ROOT, 'out', 'audiogen')
PART = os.path.join(HERE, 'parts', 'music.json')
PAD = 24000
TARGET_LUFS = -20.0
F32 = np.float32

# ==========================================================================
# music theory
# ==========================================================================
SCALES = dict(major=[0, 2, 4, 5, 7, 9, 11], minor=[0, 2, 3, 5, 7, 8, 10],
              dorian=[0, 2, 3, 5, 7, 9, 10], phrygian=[0, 1, 3, 5, 7, 8, 10])
PCS = {'C': 0, 'C#': 1, 'D': 2, 'D#': 3, 'E': 4, 'F': 5, 'F#': 6, 'G': 7, 'G#': 8,
       'A': 9, 'A#': 10, 'B': 11}


class Key:
    def __init__(self, name):
        t, m = name.split()
        self.name = name
        self.pc = PCS[t]
        self.sc = SCALES[m]

    def n(self, deg, octv):
        """MIDI note of scale degree `deg` (0 = tonic, may exceed 0..6)."""
        o, d = divmod(int(deg), 7)
        return 12 * (octv + 1 + o) + self.pc + self.sc[d]

    def pcs(self, root, n=3):
        return [(self.pc + self.sc[(root + 2 * i) % 7]) % 12 for i in range(n)]

    def voiced(self, root, lo, n=3):
        """Chord tones folded into [lo, lo+12): smooth voice leading."""
        return sorted(lo + ((pc - lo) % 12) for pc in self.pcs(root, n))

    def root(self, root, lo):
        pc = self.pcs(root, 1)[0]
        return lo + ((pc - lo) % 12)

    def fifth(self, root):
        p = self.pcs(root, 3)
        return (p[2] - p[0]) % 12

    def snap(self, deg, root):
        """Nearest chord-tone scale degree (triad of `root`) to `deg`."""
        for d in (0, -1, 1, -2, 2):
            if (deg + d - root) % 7 in (0, 2, 4):
                return deg + d
        return deg

    def arp(self, root, lo, count, n=3):
        """Ascending chord tones starting at/above lo."""
        v = self.voiced(root, lo, n)
        return [v[i % len(v)] + 12 * (i // len(v)) for i in range(count)]


def gen_motif(rng, nbars=2, grid=2, density=0.55, start=4, lo=0, hi=9, leap=0.15, rest=1.0):
    """Seeded melodic motif: list of [beat, degree, dur, strong]. Notes on
    beats 1/3 are 'strong' (later snapped to chord tones); motion is mostly
    stepwise with occasional leaps, reflected at the range limits."""
    notes = []
    d = start
    total = nbars * 4
    for i in range(total * grid):
        beat = i / grid
        onbeat = i % grid == 0
        strong = onbeat and int(beat) % 2 == 0
        p = 1.0 if i == 0 else (0.92 if strong else density if onbeat else density * 0.55)
        if beat >= total - rest:
            p = 0.0
        if rng.random() >= p:
            continue
        if notes:
            if rng.random() > leap:
                st = int(rng.choice([-2, -1, 1, 2], p=[0.15, 0.4, 0.3, 0.15]))
            else:
                st = int(rng.choice([-4, -3, 3, 4]))
            d += st
            if d > hi:
                d = 2 * hi - d
            if d < lo:
                d = 2 * lo - d
        notes.append([beat, d, 0.0, strong])
    for a, b in zip(notes, notes[1:] + [[total - rest, 0, 0, 0]]):
        a[2] = min(b[0] - a[0], 2.5)
    return notes


def vary(rng, motif, nbars=2, end_long=True):
    """Variation: keep the head, change the tail, end on a long strong note."""
    m = [list(x) for x in motif]
    k = max(1, len(m) // 3)
    for x in m[-k:]:
        x[1] += int(rng.choice([-2, -1, 1, 2]))
    if end_long:
        m[-1][3] = True
        m[-1][2] = max(m[-1][2], min(2.0, nbars * 4 - 0.5 - m[-1][0]))
    return m


def join(*parts):
    """Concatenate (motif, offset_beats) pairs."""
    out = []
    for m, off in parts:
        out += [[b + off, d, du, s] for b, d, du, s in m]
    return out


# ==========================================================================
# instruments  (note = MIDI number, dur = gate seconds) -> mono (n,) or (n,2)
# ==========================================================================
def _t(n):
    return np.arange(n) / SR


def _norm(y, peak=0.9):
    return y * (peak / (np.abs(y).max() + 1e-9))


def i_sawbass(note, dur, rng, cut=700., q=1.3, env=0.16, sub=0.6, rel=0.05, sus=0.65):
    f = float(midi_hz(note))
    e = adsr(dur * SR, 0.004, 0.3, sus, rel)
    n = len(e)
    t = _t(n)
    x = saw(f, n) * 0.7 + pulse(f * 1.004, n, 0.5, 0.3) * 0.3
    y = sweep_filter(x, 80 + cut * (0.3 + 0.7 * np.exp(-t / env)), q)
    y = y + sub * np.sin(TAU * f * t)
    return np.tanh(1.2 * y * e) * 0.8


def i_fmbass(note, dur, rng, idx=3.0, rel=0.07, lpf=2000.):
    f = float(midi_hz(note))
    e = adsr(dur * SR, 0.003, 0.35, 0.55, rel)
    n = len(e)
    t = _t(n)
    y = fm(f, n, 1.0, idx * np.exp(-t / 0.10) + 0.5) * 0.75 + 0.45 * np.sin(TAU * f * t)
    return lp(y, lpf) * e * 0.85


def i_tribass(note, dur, rng):
    f = float(midi_hz(note))
    e = adsr(dur * SR, 0.002, 0.05, 0.9, 0.015)
    return tri(f, len(e)) * e * 0.9


def i_sub(note, dur, rng, att=0.01, rel=0.12, h2=0.12):
    f = float(midi_hz(note))
    e = adsr(dur * SR, att, 0.25, 0.8, rel)
    t = _t(len(e))
    return (np.sin(TAU * f * t) + h2 * np.sin(2 * TAU * f * t) + 0.5 * h2 * np.sin(3 * TAU * f * t)) * e * 0.85


def i_pluck(note, dur, rng, cut=2500., env=0.11, dec=0.35, q=1.2, pw=0.35):
    f = float(midi_hz(note))
    e = adsr(dur * SR, 0.002, dec, 0.0, 0.07)
    n = len(e)
    t = _t(n)
    x = saw(f, n) * 0.6 + pulse(f * 0.998, n, pw, 0.2) * 0.4
    y = sweep_filter(x, 180 + cut * np.exp(-t / env), q)
    return y * e * 0.9


def i_superpad(note, dur, rng, cut=1600., att=0.5, rel=0.9, det=0.011):
    f = float(midi_hz(note))
    e = adsr(dur * SR, att, 0.6, 0.85, rel)
    x = supersaw(f, len(e), rng, det)
    return lp(x, cut, 2) * e[:, None] * 0.9


def i_warmpad(note, dur, rng, cut=900., att=0.7, rel=1.1):
    f = float(midi_hz(note))
    e = adsr(dur * SR, att, 0.8, 0.85, rel)
    n = len(e)
    c = tri(f, n, rng.random()) * 0.5
    y = np.stack([saw(f * 0.997, n, rng.random()) * 0.5 + c,
                  saw(f * 1.003, n, rng.random()) * 0.5 + c], axis=1)
    return lp(y, cut, 4) * e[:, None] * 0.9


def i_sinepad(note, dur, rng, att=1.0, rel=1.5, h2=0.2):
    f = float(midi_hz(note))
    e = adsr(dur * SR, att, 1.0, 0.85, rel)
    n = len(e)
    t = _t(n)
    ph = rng.random(4) * TAU
    l = np.sin(TAU * f * t + ph[0]) + h2 * np.sin(2 * TAU * f * t + ph[1])
    r = np.sin(TAU * f * 1.0015 * t + ph[2]) + h2 * np.sin(2 * TAU * f * 1.001 * t + ph[3])
    trem = 1.0 - 0.15 * (0.5 + 0.5 * np.sin(TAU * 0.31 * t + ph[0]))
    return np.stack([l, r], axis=1) * (e * trem)[:, None] * 0.75


_VOW = dict(a=(700, 1100, 2600), o=(450, 800, 2600), u=(350, 700, 2500))


def i_choir(note, dur, rng, att=0.5, rel=0.9, vowel='a'):
    f = float(midi_hz(note))
    e = adsr(dur * SR, att, 0.8, 0.85, rel)
    n = len(e)
    src = supersaw(f, n, rng, 0.007)
    f1, f2, f3 = _VOW[vowel]
    y = (sc.biquad(src, 'bp', f1, 5.0) + 0.5 * sc.biquad(src, 'bp', f2, 6.0)
         + 0.1 * sc.biquad(src, 'bp', f3, 7.0) + 0.2 * lp(src, 350))
    return y * e[:, None] * 2.2


def i_strings(note, dur, rng, att=0.012, dec=0.22, sus=0.0, rel=0.10, cut=3000., det=0.004):
    f = float(midi_hz(note))
    e = adsr(dur * SR, att, dec, sus, rel)
    n = len(e)
    a, b, c = (saw(f * (1 + d), n, rng.random()) for d in (-det, 0.0, det))
    y = np.stack([b * 0.6 + a * 0.6 + c * 0.2, b * 0.6 + c * 0.6 + a * 0.2], axis=1)
    y = lp(hp(y, 110), cut, 2)
    return y * e[:, None] * 0.6


def i_tremstr(note, dur, rng, rate=8.0, depth=0.7, cut=4000., att=0.3, rel=0.5):
    y = i_strings(note, dur, rng, att=att, dec=0.5, sus=0.85, rel=rel, cut=cut, det=0.005)
    t = _t(len(y))
    return y * (1.0 - depth * (0.5 + 0.5 * np.sin(TAU * rate * t - 1.57)))[:, None]


def i_brass(note, dur, rng, att=0.3, rel=0.35, cut=1500., sus=0.85):
    f = float(midi_hz(note))
    e = adsr(dur * SR, att, 0.4, sus, rel)
    n = len(e)
    t = _t(n)
    fa = f * (1.0 + 0.003 * np.sin(TAU * 5.0 * t) * np.clip((t - 0.25) / 0.3, 0, 1))
    x = saw(fa, n) * 0.6 + saw(fa * 1.003, n, 0.37) * 0.4
    y = sweep_filter(x, 220 + cut * e ** 1.5, 0.9)
    return y * e * 0.85


def i_epiano(note, dur, rng, bright=1.0, t60=2.2):
    f = float(midi_hz(note))
    e = adsr(dur * SR, 0.003, t60 * 0.8, 0.12, 0.22)
    n = len(e)
    t = _t(n)
    kb = min(1.0, (300.0 / f) ** 0.5)
    y = fm(f, n, 1.0, bright * kb * (1.5 * np.exp(-t / 0.35) + 0.22))
    if f * 14 < 16000:
        y = y + 0.05 * np.sin(TAU * f * 14 * t) * np.exp(-t / 0.04)
    return y * e * 0.85


def i_bell(note, dur, rng, ratio=3.5, idx=1.6, t60=2.0):
    f = float(midi_hz(note))
    n = int(t60 * SR)
    t = _t(n)
    y = fm(f, n, ratio, idx * np.exp(-t / (t60 * 0.18)) + 0.15) * np.exp(-6.9 * t / t60)
    y[:96] *= np.linspace(0, 1, 96)
    return taper(y, 0.02) * 0.8


def i_tine(note, dur, rng, t60=1.2, parts=((1.0, 1.0), (2.76, 0.3), (5.4, 0.1)), pw=1.0, click=0.08):
    """Additive struck bar / tine: glockenspiel, marimba, music box."""
    f = float(midi_hz(note))
    n = int(t60 * SR)
    t = _t(n)
    y = np.zeros(n)
    for r, a in parts:
        if f * r > 15000:
            continue
        y += a * np.sin(TAU * f * r * t) * np.exp(-6.9 * t * (r ** pw) / t60)
    if click:
        k = int(0.004 * SR)
        y[:k] += click * hp(rng.standard_normal(k), 1500) * np.linspace(1, 0, k)
    y[:48] *= np.linspace(0, 1, 48)
    return taper(y, 0.02) * 0.75


MARIMBA = dict(parts=((1.0, 1.0), (3.93, 0.32), (9.2, 0.08)), pw=1.7, t60=0.7, click=0.12)
GLOCK = dict(parts=((1.0, 1.0), (2.76, 0.28), (5.4, 0.08)), pw=1.0, t60=1.3, click=0.05)
MBOX = dict(parts=((1.0, 1.0), (2.0, 0.1), (3.01, 0.22), (6.3, 0.05)), pw=0.9, t60=1.7, click=0.1)


def i_piano(note, dur, rng, bright=0.6, tau0=1.5):
    """Piano-like: inharmonic additive partials, faster decay up the series,
    soft hammer thump, damper release at gate end."""
    f = float(midi_hz(note))
    ng = int(dur * SR)
    n = ng + int(0.3 * SR)
    t = _t(n)
    K = int(max(3, min(14, 9000.0 / f)))
    k = np.arange(1, K + 1)[:, None]
    fk = f * k * np.sqrt(1.0 + 0.0004 * k * k)
    amp = k ** -1.15 * np.exp(-(k - 1) / (3.0 + 9.0 * bright))
    tau = tau0 * (261.6 / f) ** 0.45 / (1.0 + 0.35 * (k - 1))
    ph = rng.random((K, 1)) * 0.4
    y = (amp * np.sin(TAU * fk * t[None, :] + ph) * np.exp(-t[None, :] / tau)).sum(axis=0)
    kk = int(0.012 * SR)
    y[:kk] += 0.06 * lp(rng.standard_normal(kk), 1200) * np.linspace(1, 0, kk)
    y[:96] *= np.linspace(0, 1, 96)
    y[ng:] *= np.exp(-_t(n - ng) / 0.06)
    return taper(y, 0.02) * 0.6


def i_ks(note, dur, rng, t60=1.0, bright=0.5, lpf=None, pick=0.4, damp=True, hpf=90.):
    f = float(midi_hz(note))
    ng = int(dur * SR)
    n = int(min(t60 * 1.1, 3.0) * SR) if not damp else min(int(t60 * 1.1 * SR), ng + int(0.12 * SR))
    y = sc.ks_pluck(f, n, rng, t60, bright, pick)
    if damp and ng < n:
        y[ng:] *= np.exp(-_t(n - ng) / 0.03)
    y = hp(y, hpf)
    if lpf:
        y = lp(y, lpf)
    return taper(y, 0.01, 0.0005) * 0.8


def i_whistle(note, dur, rng, vib=0.006):
    f = float(midi_hz(note))
    e = adsr(dur * SR, 0.045, 0.1, 0.85, 0.08)
    n = len(e)
    t = _t(n)
    fa = f * (1.0 + vib * np.sin(TAU * 5.5 * t) * np.clip((t - 0.15) / 0.15, 0, 1)
              - 0.02 * np.exp(-t / 0.03))
    y = sine(fa, n) + 0.06 * sine(fa * 2, n)
    br = sc.biquad(rng.standard_normal(n), 'bp', f, 9.0) * 0.35
    return (y + br) * e * 0.7


def i_pulse(note, dur, rng, pw=0.25, dec=0.25, sus=0.7, rel=0.04, vib=0.0, lpf=6500.):
    f = float(midi_hz(note))
    e = adsr(dur * SR, 0.003, dec, sus, rel)
    n = len(e)
    if vib:
        t = _t(n)
        f = f * (1.0 + vib * np.sin(TAU * 6.0 * t) * np.clip((t - 0.14) / 0.1, 0, 1))
    return lp(pulse(f, n, pw), lpf, 1) * e * 0.6


def i_softlead(note, dur, rng, cut=2400., att=0.02, rel=0.18):
    f = float(midi_hz(note))
    e = adsr(dur * SR, att, 0.35, 0.75, rel)
    n = len(e)
    t = _t(n)
    fa = f * (1.0 + 0.004 * np.sin(TAU * 5.2 * t) * np.clip((t - 0.2) / 0.2, 0, 1))
    y = tri(fa, n) + 0.25 * sine(fa * 2, n) + 0.15 * saw(fa, n)
    return lp(y, cut) * e * 0.7


def i_drone(note, dur, rng, cut=240., att=1.5, rel=2.0):
    f = float(midi_hz(note))
    e = adsr(dur * SR, att, 1.0, 0.9, rel)
    n = len(e)
    t = _t(n)
    s = np.sin(TAU * f * 0.5 * t) * 0.7
    y = np.stack([saw(f * 0.997, n, rng.random()) + s, saw(f * 1.003, n, rng.random()) + s], axis=1)
    return lp(y, cut, 4) * e[:, None] * 0.7


def i_fmhit(note, dur, rng, t60=2.2, ratio=1.41, idx=4.0):
    f = float(midi_hz(note))
    n = int(t60 * SR)
    t = _t(n)
    fa = f * (1.0 + 0.04 * np.exp(-t / 0.05))
    y = fm(fa, n, ratio, idx * np.exp(-t / 0.25) + 0.4) * np.exp(-6.9 * t / t60)
    k = int(0.02 * SR)
    y[:k] += 0.3 * lp(rng.standard_normal(k), 900) * np.linspace(1, 0, k)
    y[:48] *= np.linspace(0, 1, 48)
    return taper(lp(y, 3500), 0.03) * 0.8


def i_rev(note, dur, rng, src='bell'):
    """Reversed swell that ends (abruptly, like a reverse cymbal) at its gate."""
    n = int(dur * SR)
    if src == 'bell':
        y = lp(i_bell(note, dur, rng, idx=0.7, t60=max(dur, 0.5)), 3000)[:n]
    elif src == 'pad':
        y = i_sinepad(note, dur * 0.3, rng, att=0.01, rel=dur * 0.7)[:n]
    else:
        y = d_crash(note, dur, rng, tau=dur * 0.35, n_s=dur)[:n]
    y = np.ascontiguousarray(y[::-1])
    return taper(y, 0.03, 0.02)


def i_riser(note, dur, rng, f0=250., f1=6000., tone=0.0, pw=1.8, q=1.6):
    n = int(dur * SR)
    t = _t(n) / max(dur, 1e-6)
    fc = f0 * (f1 / f0) ** t
    y = np.stack([sweep_filter(rng.standard_normal(n), fc, q, 'bp', 128) for _ in range(2)], axis=1)
    y *= 3.0
    if tone:
        f = float(midi_hz(note))
        s = lp(saw(f * 2.0 ** (t - 1.0), n), 2500) * tone
        y += s[:, None]
    y *= (t ** pw)[:, None]
    return taper(y, 0.01) * 0.6


# ---- drums ---------------------------------------------------------------
def d_kick(note, dur, rng, f0=150., f1=48., tp=0.028, ta=0.20, click=0.2, drive=1.5, n_s=0.5, lpf=None):
    n = int(n_s * SR)
    t = _t(n)
    f = f1 + (f0 - f1) * np.exp(-t / tp)
    y = np.sin(TAU * np.cumsum(f) / SR) * np.exp(-t / ta)
    if click:
        k = int(0.004 * SR)
        y[:k] += click * hp(rng.standard_normal(k), 2500) * np.linspace(1, 0, k)
    y = np.tanh(y * drive) / math.tanh(drive)
    if lpf:
        y = lp(y, lpf)
    return taper(y, 0.02) * 0.95


KICK_SOFT = dict(f0=105., f1=50., tp=0.03, ta=0.13, click=0.0, drive=1.0, n_s=0.4, lpf=900.)
KICK_HEART = dict(f0=75., f1=40., tp=0.04, ta=0.16, click=0.0, drive=1.2, n_s=0.5, lpf=400.)
KICK_BAP = dict(f0=125., f1=52., tp=0.035, ta=0.22, click=0.1, drive=2.2, n_s=0.55, lpf=3000.)
KICK_BIG = dict(f0=110., f1=42., tp=0.05, ta=0.42, click=0.25, drive=2.0, n_s=1.1)


def d_snare(note, dur, rng, tone=190., tn=0.09, tt=0.06, nmix=0.7, lo=1400., hi=8500., n_s=0.4):
    n = int(n_s * SR)
    t = _t(n)
    f = tone + 60 * np.exp(-t / 0.012)
    body = np.sin(TAU * np.cumsum(f) / SR) * np.exp(-t / tt) + 0.4 * np.sin(TAU * tone * 1.76 * t) * np.exp(-t / (tt * 0.6))
    nz = lp(hp(rng.standard_normal(n), lo), hi) * np.exp(-t / tn)
    y = body * (1 - nmix * 0.5) + nz * nmix
    return taper(y, 0.02) * 0.7


SN_LOFI = dict(tone=175., tn=0.075, tt=0.07, nmix=0.6, lo=900., hi=4500.)
SN_TIGHT = dict(tone=210., tn=0.05, tt=0.04, nmix=0.75, lo=1800., hi=8000., n_s=0.2)
SN_BIG = dict(tone=150., tn=0.20, tt=0.12, nmix=0.7, lo=700., hi=7000., n_s=0.8)
SN_BRUSH = dict(tone=200., tn=0.06, tt=0.03, nmix=0.95, lo=2500., hi=7500., n_s=0.25)


def d_clap(note, dur, rng, lo=900., hi=3200., tail=0.09):
    n = int(0.4 * SR)
    t = _t(n)
    env = np.zeros(n)
    for d0 in (0.0, 0.011, 0.023):
        m = t >= d0
        env[m] = np.maximum(env[m], np.exp(-(t[m] - d0) / 0.0045))
    m = t >= 0.03
    env[m] = np.maximum(env[m], 0.7 * np.exp(-(t[m] - 0.03) / tail))
    return taper(bp(rng.standard_normal(n), lo, hi) * env, 0.02) * 1.3


def d_hat(note, dur, rng, open=False, tau=None, cut=7000.):
    tau = tau or (0.16 if open else 0.028)
    n = int(min(0.9, tau * 6) * SR)
    t = _t(n)
    y = rng.standard_normal(n)
    for fq in (2053., 3141., 4127., 5237., 6563., 8311.):
        y += 0.35 * np.sign(np.sin(TAU * fq * t))
    y = hp(y, cut, 4)
    return taper(y * np.exp(-t / tau), 0.01, 0.0005) * 0.5


def d_shaker(note, dur, rng, tau=0.04):
    n = int(0.22 * SR)
    t = _t(n)
    env = np.minimum(t / 0.012, 1.0) * np.exp(-np.maximum(t - 0.012, 0) / tau)
    return taper(bp(rng.standard_normal(n), 4500, 10000) * env, 0.02) * 0.8


def d_rim(note, dur, rng, f=1750.):
    n = int(0.08 * SR)
    t = _t(n)
    y = np.sin(TAU * f * t) * np.exp(-t / 0.008) + 0.7 * np.sin(TAU * f * 0.47 * t) * np.exp(-t / 0.016)
    y[:96] += 0.3 * hp(rng.standard_normal(96), 3000) * np.linspace(1, 0, 96)
    return taper(y, 0.01) * 0.7


def d_tom(note, dur, rng, ta=0.22):
    f = float(midi_hz(note))
    n = int(ta * 4 * SR)
    t = _t(n)
    fa = f * (1.0 + 0.6 * np.exp(-t / 0.035))
    y = np.sin(TAU * np.cumsum(fa) / SR) * np.exp(-t / ta)
    y += 0.15 * lp(rng.standard_normal(n), 2500) * np.exp(-t / 0.02)
    return taper(y, 0.02) * 0.85


def d_tick(note, dur, rng, f=2300., tau=0.0035):
    n = int(0.05 * SR)
    t = _t(n)
    y = np.sin(TAU * f * t) * np.exp(-t / tau) + 0.4 * np.sin(TAU * f * 2.3 * t) * np.exp(-t / (tau * 0.5))
    y[:72] += 0.25 * hp(rng.standard_normal(72), 4000) * np.linspace(1, 0, 72)
    return taper(y, 0.01) * 0.6


def d_taiko(note, dur, rng, f0=105., f1=58., ta=0.45, n_s=1.4, stick=0.4):
    n = int(n_s * SR)
    t = _t(n)
    f = f1 + (f0 - f1) * np.exp(-t / 0.06)
    y = np.sin(TAU * np.cumsum(f) / SR) * np.exp(-t / ta)
    y += 0.5 * np.sin(TAU * np.cumsum(f * 1.59) / SR) * np.exp(-t / (ta * 0.35))
    y += 0.45 * lp(rng.standard_normal(n), 450) * np.exp(-t / 0.16)
    y += stick * lp(rng.standard_normal(n), 2200) * np.exp(-t / 0.012)
    return taper(np.tanh(y * 1.6) / math.tanh(1.6), 0.03) * 0.9


def d_boom(note, dur, rng, f0=75., f1=30., ta=1.2, n_s=3.5, nz=0.5):
    n = int(n_s * SR)
    t = _t(n)
    f = f1 + (f0 - f1) * np.exp(-t / 0.15)
    s = np.sin(TAU * np.cumsum(f) / SR) * np.exp(-t / ta)
    s = np.tanh(s * 1.8) / math.tanh(1.8)
    fc = 180 + 2600 * np.exp(-t / 0.35)
    y = np.stack([sweep_filter(rng.standard_normal(n), fc, 0.8, 'lp', 128) for _ in range(2)], axis=1)
    y = y * (np.exp(-t / 0.55) * nz)[:, None] + s[:, None]
    return taper(y, 0.05) * 0.85


def d_crash(note, dur, rng, tau=0.8, n_s=None, lo=2500., hi=9000.):
    n = int((n_s or tau * 5) * SR)
    t = _t(n)
    y = np.stack([lp(hp(rng.standard_normal(n), lo), hi) for _ in range(2)], axis=1)
    return taper(y * np.exp(-t / tau)[:, None], 0.03, 0.002) * 0.5


def d_chipnoise(note, dur, rng, rate=9000., tau=0.05, n_s=None):
    n = int((n_s or tau * 5) * SR)
    vals = rng.choice([-1.0, 1.0], size=int(n * rate / SR) + 2)
    y = vals[(np.arange(n) * (rate / SR)).astype(np.int64)] * np.exp(-_t(n) / tau)
    return taper(lp(y, 9000, 1), 0.005) * 0.5


def d_chipkick(note, dur, rng):
    n = int(0.3 * SR)
    t = _t(n)
    f = 45 + 260 * np.exp(-t / 0.03)
    ph = (0.25 + np.cumsum(f) / SR) % 1.0      # start at the zero crossing
    return taper((1 - 4 * np.abs(ph - 0.5)) * np.exp(-t / 0.08), 0.01) * 0.9


# ---- loop-periodic noise beds --------------------------------------------
def bed_hiss(n, rng):
    return np.stack([sc.shaped_noise(n, rng, lambda f: np.sqrt(1.0 / (1.0 + (f / 7000.) ** 4))
                                     * (f / (f + 600.))) for _ in range(2)], axis=1)


def bed_crackle(n, rng):
    y = np.zeros((n, 2))
    cnt = int(n / SR * 7)
    pos = rng.integers(0, n - 64, cnt)
    amp = rng.random(cnt) ** 3
    pan = rng.random(cnt)
    k = np.exp(-np.arange(48) / 6.0) * np.sin(np.arange(48) * 0.9)
    for p, a, pn in zip(pos, amp, pan):
        y[p:p + 48, 0] += k * a * (1 - pn)
        y[p:p + 48, 1] += k * a * pn
    return y * 4.0


def bed_wind(n, rng, lo=120., hi=700.):
    y = np.stack([sc.shaped_noise(n, rng, lambda f: (f / (f + lo)) / (1.0 + (f / hi) ** 2))
                  for _ in range(2)], axis=1)
    t = np.arange(n) / n
    m = 0.6 + 0.25 * np.sin(TAU * 3 * t) + 0.15 * np.sin(TAU * 7 * t + 1.0)
    return y * m[:, None]


# ==========================================================================
# sequencer
# ==========================================================================
class Stem:
    def __init__(self, song, name, inst, gain=-12.0, pan=0.0, rev=0.0, dly=0.0, dly_beats=0.75,
                 dly_fb=0.4, chorus=None, sat=0.0, lpf=None, hpf=None, duck=0.0, width=1.0,
                 spread=0.0, intro=(0.0, 1.5), auto_lp=None, auto_gain=None, wow=False, p=None,
                 bed=None):
        self.song, self.name, self.inst = song, name, inst
        self.gain, self.pan, self.rev, self.dly = gain, pan, rev, dly
        self.dly_beats, self.dly_fb = dly_beats, dly_fb
        self.chorus, self.sat, self.lpf, self.hpf = chorus, sat, lpf, hpf
        self.duck, self.width, self.spread, self.intro = duck, width, spread, intro
        self.auto_lp, self.auto_gain, self.wow = auto_lp, auto_gain, wow
        self.p = p or {}
        self.bed = bed
        self.ev = []

    def add(self, beat, note=60, dur=0.25, vel=1.0, **kw):
        sw = self.song.swing
        if sw:
            u, r = sw
            q, fr = divmod(beat, u)
            fr /= u
            fr = fr * 2 * r if fr < 0.5 else r + (fr - 0.5) * 2 * (1 - r)
            beat = (q + fr) * u
        pan = self.pan + self.spread * math.sin(len(self.ev) * 2.399963)
        self.ev.append((float(beat), note, float(dur), float(vel), pan, tuple(sorted(kw.items()))))


class Song:
    def __init__(self, id, title, key, bpm, bars, seed, energy, tags, intro=1, end=2, hold=0,
                 phrase=4, rt=2.0, damp=0.4, swing=None, riser=('noise', -18.0), ratio=2.0,
                 tail=6.0, wet_lo=220., wet_hi=6500.):
        self.id, self.title, self.bpm, self.bars, self.seed = id, title, bpm, bars, seed
        self.key = Key(key)
        self.mood = id.rsplit('_', 1)[0]
        self.energy, self.tags = energy, tags
        self.intro_bars, self.end_bars, self.hold, self.phrase = intro, end, hold, phrase
        self.rt, self.damp, self.swing, self.riser = rt, damp, swing, riser
        self.ratio, self.tail = ratio, tail
        self.wet_lo, self.wet_hi = wet_lo, wet_hi
        self.stems = []
        self.duck_beats = []
        self.rng = np.random.default_rng(seed)
        self.E = bars * 4          # beat of the ending downbeat

    def stem(self, name, inst, gain=-12.0, **kw):
        st = Stem(self, name, inst, gain, **kw)
        self.stems.append(st)
        return st

    def bed(self, name, fn, gain, **kw):
        st = Stem(self, name, None, gain, bed=fn, **kw)
        self.stems.append(st)
        return st


# ---- pattern helpers -----------------------------------------------------
VEL = {'x': 1.0, 'o': 0.72, '.': 0.42}


def P(st, bar, pattern, note=60, dur=None, vel=1.0, **kw):
    """Step pattern over one bar: x accent, o normal, . ghost, - rest."""
    g = len(pattern)
    step = 4.0 / g
    for i, c in enumerate(pattern):
        if c in VEL:
            st.add(bar * 4 + i * step, note, dur if dur else step, VEL[c] * vel, **kw)


def bassline(st, bar, pattern, root, fifth=7, vel=1.0, gate=0.9, **kw):
    """r root, R accented root, o octave up, 5 fifth, = tie, - rest."""
    g = len(pattern)
    step = 4.0 / g
    i = 0
    while i < g:
        c = pattern[i]
        if c in 'rRo5':
            j = i + 1
            while j < g and pattern[j] == '=':
                j += 1
            nn = root + {'r': 0, 'R': 0, 'o': 12, '5': fifth}[c]
            st.add(bar * 4 + i * step, nn, (j - i) * step * gate, vel * (1.0 if c == 'R' else 0.85), **kw)
            i = j
        else:
            i += 1


def arp(st, bar, tones, order, grid=16, gate=0.8, vel=0.8, acc=None, beats=4.0, start=0.0, **kw):
    step = 4.0 / grid
    for i in range(int(round(beats / step))):
        o = order[i % len(order)]
        if o is None:
            continue
        nn = tones[o % len(tones)] + 12 * (o // len(tones))
        v = vel * (acc[i % len(acc)] if acc else 1.0)
        st.add(bar * 4 + start + i * step, nn, step * gate, v, **kw)


def chord(st, bar, tones, beats=4.0, vel=0.8, gap=0.3, start=0.0, strum=0.0, **kw):
    for i, nn in enumerate(tones):
        st.add(bar * 4 + start + i * strum, nn, beats - gap, vel, **kw)


def mel(st, key, bar0, motif, degs, octv, vel=0.8, gate=0.92, **kw):
    """Realise a motif over the chords `degs` (one per bar): strong notes are
    snapped to chord tones, the rest stay on the scale."""
    for bt, d, du, strong in motif:
        root = degs[int(bt // 4) % len(degs)]
        dd = key.snap(d, root) if strong else d
        st.add(bar0 * 4 + bt, key.n(dd, octv), max(0.1, du * gate), vel * (1.0 if strong else 0.84), **kw)


def ramp(b0, b1, v0, v1, expo=True):
    def f(b):
        u = np.clip((np.asarray(b, dtype=np.float64) - b0) / (b1 - b0), 0.0, 1.0)
        return v0 * (v1 / v0) ** u if expo else v0 + (v1 - v0) * u
    return f


def roll(st, b0, b1, v0=0.3, v1=1.0, plan=((1.0, 0.25), (0.5, 0.5), (0.25, 0.8), (0.125, 1.0)), **kw):
    """Accelerating roll from beat b0 to b1: plan = (step_beats, until_frac)."""
    b = b0
    while b < b1 - 1e-6:
        u = (b - b0) / (b1 - b0)
        step = next(s for s, lim in plan if u < lim)
        st.add(b, 60, step, v0 + (v1 - v0) * u ** 1.5, **kw)
        b += step


# ==========================================================================
# rendering
# ==========================================================================
def _voice(st, seed, cache, note, dur_s, kw):
    key = (note, int(round(dur_s * SR)), kw)
    v = cache.get(key)
    if v is None:
        rng = np.random.default_rng([seed, zlib.crc32(repr((st.name, key)).encode())])
        params = dict(st.p)
        params.update(dict(kw))
        v = np.asarray(st.inst(note, dur_s, rng, **params), dtype=F32)
        cache[key] = v
    return v


def render(s, stats=False):
    """Render the linear timeline; return dict(intro, body, end, info)."""
    spb = 60.0 / s.bpm * SR
    bar = 4 * spb
    N = int(round(s.bars * bar))
    I = int(round(s.intro_bars * bar))
    Lb = (s.hold or s.bars) * 4
    L = int(round(Lb * spb)) if s.hold else N
    Pbars = s.intro_bars + int(math.ceil(8.0 * SR / bar))
    Pb = Pbars * 4
    Pn = int(round(Pb * spb))
    EM = int(round(s.end_bars * bar)) + int(s.tail * SR)
    T = Pn + N + EM
    E = s.bars * 4

    def pos(beat):
        if beat >= E:
            return Pn + N + int(round((beat - E) * spb))
        return Pn + int(round(beat * spb))

    def mapped_beats(idx):
        b = (np.asarray(idx, dtype=np.float64) - Pn) / spb
        return np.where(b < 0, np.mod(b, Lb), b)

    ir = sc.reverb_ir(s.rt, s.damp, 0.018, s.wet_lo, s.wet_hi)
    tt = (np.arange(T, dtype=np.float64) - Pn)

    def lfo_phase(rate_hz):
        cyc = max(1, round(rate_hz * L / SR))
        return (TAU * cyc / L) * tt

    # sidechain envelope
    duck_env = None
    if s.duck_beats:
        duck_env = np.zeros(T, dtype=F32)
        n1 = int(spb)
        shape = np.exp(-np.arange(n1) / (0.22 * spb)).astype(F32)
        shape[:144] *= np.linspace(0, 1, 144)
        shape *= np.linspace(1, 0, n1) ** 0.25
        times = []
        for b in s.duck_beats:
            times.append(pos(b))
            if b < Lb:
                k = 1
                while b - k * Lb >= -Pb:
                    times.append(pos(b) - k * L)
                    k += 1
        for i in times:
            if 0 <= i < T - n1:
                np.maximum(duck_env[i:i + n1], shape, out=duck_env[i:i + n1])

    hp30 = sc._butter(2, 30.0, 'high')
    mix = np.zeros((T, 2), dtype=F32)
    intro_mix = np.zeros((I, 2), dtype=F32)
    u = np.linspace(0.0, 1.0, I, endpoint=False)
    levels = {}
    for si, st in enumerate(s.stems):
        buf = np.zeros((T, 2), dtype=F32)
        if st.bed is not None:
            rng = np.random.default_rng([s.seed, 7000 + si])
            loop = np.asarray(st.bed(L, rng), dtype=F32)
            idx = np.mod(np.arange(Pn + N) - Pn, L)
            buf[:Pn + N] = loop[idx]
            nf = min(EM, int(bar * 1.5))
            buf[Pn + N:Pn + N + nf] = loop[np.arange(nf) % L] * (np.cos(np.linspace(0, math.pi / 2, nf)) ** 2)[:, None]
        else:
            cache = {}
            evs = []
            for (b, note, dur, vel, pan, kw) in st.ev:
                evs.append((pos(b), note, dur, vel, pan, kw))
                if b < Lb:
                    k = 1
                    while b - k * Lb >= -Pb - 1e-9:
                        evs.append((pos(b) - k * L, note, dur, vel, pan, kw))
                        k += 1
            for (i0, note, dur, vel, pan, kw) in evs:
                if i0 < 0 or i0 >= T:
                    continue
                v = _voice(st, s.seed, cache, note, dur * 60.0 / s.bpm, kw)
                n = min(len(v), T - i0)
                a = (min(1.0, max(-1.0, pan)) + 1.0) * math.pi / 4.0
                gl, gr = math.cos(a) * 1.4142 * vel, math.sin(a) * 1.4142 * vel
                if v.ndim == 1:
                    buf[i0:i0 + n, 0] += v[:n] * gl
                    buf[i0:i0 + n, 1] += v[:n] * gr
                else:
                    buf[i0:i0 + n, 0] += v[:n, 0] * min(1.0, gl) * (vel if gl > vel else 1.0)
                    buf[i0:i0 + n, 1] += v[:n, 1] * min(1.0, gr) * (vel if gr > vel else 1.0)
        if st.hpf:
            buf = hp(buf, st.hpf).astype(F32)
        if st.lpf:
            buf = lp(buf, st.lpf).astype(F32)
        if st.sat:
            buf = sc.saturate(buf, st.sat).astype(F32)
        if st.chorus:
            rate, depth, cmix = st.chorus
            buf = sc.chorus(buf, lfo_phase(rate), depth, 9.0, cmix).astype(F32)
        if st.wow:
            buf = sc.wow_flutter(buf, lfo_phase(0.55), lfo_phase(6.3)).astype(F32)
        if st.auto_lp is not None:
            blk = 256
            centers = np.arange(0, T, blk) + blk // 2
            fc = np.repeat(st.auto_lp(mapped_beats(centers)), blk)[:T]
            buf = sweep_filter(buf, fc, 0.8, 'lp', blk).astype(F32)
        if st.auto_gain is not None:
            centers = np.arange(0, T, 64)
            g = np.repeat(db(st.auto_gain(mapped_beats(centers))), 64)[:T].astype(F32)
            buf *= g[:, None]
        if st.duck and duck_env is not None:
            buf *= (1.0 - st.duck * duck_env)[:, None]
        # stem gain = target level (dBFS RMS of the stem's loudest 10 % of 50 ms
        # frames, dry) so balances are predictable whatever the instrument
        fr = buf[Pn:Pn + ((T - Pn) // 2400) * 2400].reshape(-1, 2400 * 2)
        pw_ = np.sort(np.mean(fr.astype(np.float64) ** 2, axis=1))
        pw_ = pw_[pw_ > pw_[-1] * 1e-6]
        loud = math.sqrt(float(np.mean(pw_[-max(1, len(pw_) // 10):]))) if len(pw_) else 1.0
        buf *= db(st.gain) / max(loud, 1e-9)
        if st.width != 1.0:
            buf = sc.widen(buf, st.width).astype(F32)
        out = buf
        rev_in = buf
        if st.dly:
            w = sc.pingpong(buf, int(round(st.dly_beats * spb)), st.dly_fb) * st.dly
            out = buf + w
            rev_in = buf + 0.5 * w
        if st.rev:
            out = out + sc.convolve_reverb(rev_in, ir) * st.rev
        out = sc.signal.sosfilt(hp30, out, axis=0).astype(F32)
        mix += out
        s0, pw = st.intro
        g = np.where(u < s0, 0.0, np.clip((u - s0) / max(1e-6, 1.0 - s0), 0, 1) ** pw)
        intro_mix += out[Pn - I:Pn] * g[:, None].astype(F32)
        if stats:
            levels[st.name] = round(sc.to_db(np.sqrt(np.mean(out[Pn:Pn + N] ** 2))), 1)
    if stats:
        tot = sc.to_db(np.sqrt(np.mean(mix[Pn:Pn + N] ** 2)))
        print(s.id, 'stem RMS rel. mix:', {k: round(v - tot, 1) for k, v in levels.items()}, flush=True)

    # gentle "voice pocket": -1.5 dB around 2.3 kHz (linear, whole timeline)
    b_, a_ = sc.rbj('peak', 2300.0, 0.7, -1.5)
    mix = sc.signal.lfilter(b_, a_, mix, axis=0).astype(F32)
    intro_mix = sc.signal.lfilter(b_, a_, intro_mix, axis=0).astype(F32)
    return dict(mix=mix, intro_mix=intro_mix, P=Pn, N=N, I=I, L=L, EM=EM, bar=bar, spb=spb)


def intro_extra(s, I, spb):
    """Intro-only riser / reverse swell, absolute level (post-normalisation)."""
    kind, lev = s.riser
    if not kind:
        return None
    rng = np.random.default_rng([s.seed, 4242])
    dur = I / SR
    if kind == 'noise':
        y = i_riser(60, dur, rng, 300., 5000., 0.0, 2.2)
    elif kind == 'rev':
        y = i_rev(60, dur, rng, src='crash')
        y = lp(y, 7000)
    elif kind == 'soft':
        y = i_riser(60, dur, rng, 200., 2200., 0.0, 2.0)
    else:
        return None
    y = y[:I]
    if len(y) < I:
        y = np.concatenate([np.zeros((I - len(y), 2)), y])
    y = taper(np.array(y, dtype=np.float64), 0.006)
    return (y * (db(lev) / (np.abs(y).max() + 1e-9))).astype(F32)


def master(s, r, target=TARGET_LUFS, ceil_db=-3.0):
    mix, Pn, N, I = r['mix'], r['P'], r['N'], r['I']
    T = mix.shape[0]
    body = slice(Pn, Pn + N)
    g0 = db(TARGET_LUFS - sc.lufs(mix[body]))
    x = mix * g0
    gc = sc.comp_gain(x, ratio=s.ratio)
    x = x * gc[:, None]
    ceil = db(ceil_db)
    gs = 1.0
    for _ in range(5):
        y = x * gs
        if s.hold:                      # rise: body runs straight into the ending
            gl = sc.limiter_gain(y, ceil)
        else:                           # loop: the limiter must "see" bar 0 after the last bar
            tl = np.concatenate([y[:Pn + N], y[Pn:Pn + 4096]])
            gl = np.concatenate([sc.limiter_gain(tl, ceil)[:Pn + N], np.ones(T - Pn - N, dtype=F32)])
        z = y * gl[:, None]
        l = sc.lufs(z[body])
        if abs(target - l) < 0.005:
            break
        gs *= db(target - l)
    end = z[Pn + N:].astype(np.float64)
    if np.abs(end).max() > ceil:
        end = sc.softclip(end, ceil, 0.85)
    intro = (r['intro_mix'] * (g0 * gs) * (gc * gl)[Pn - I:Pn, None]).astype(np.float64)
    ex = intro_extra(s, I, r['spb'])
    if ex is not None:
        intro = intro + ex
    k = min(I, 960)
    intro[:k] *= np.linspace(0, 1, k)[:, None]
    if np.abs(intro).max() > ceil:
        intro = sc.softclip(intro, ceil, 0.9)
    # trim the ending where the tail has died and fade to exact zero
    env = np.abs(end).max(axis=1)
    nz = np.nonzero(env > db(-70.0))[0]
    last = int(nz[-1]) if len(nz) else 0
    Elen = min(len(end), max(last + int(0.35 * SR), int(round(s.end_bars * r['bar'])) + SR // 2))
    end = end[:Elen].copy()
    nf = min(Elen, int(0.6 * SR))
    end[-nf:] *= (np.cos(np.linspace(0, math.pi / 2, nf)) ** 2)[:, None]
    end[-1] = 0.0
    return intro.astype(F32), z[body].astype(F32), end.astype(F32)


# ==========================================================================
# encode + verify
# ==========================================================================
def _seam(a_tail, b_head, tol=0.0, gmax=(0.0, 0.0)):
    """Click metrics for the junction a_tail -> b_head (both (n,2))."""
    x = np.concatenate([a_tail[-2400:], b_head[:2400]])
    k = len(a_tail[-2400:])
    d = np.abs(np.diff(x, axis=0)).max(axis=1)
    jump = float(d[k - 1])
    nb = np.concatenate([d[max(0, k - 961):k - 1], d[k:k + 960]])
    d2 = np.abs(np.diff(x, n=2, axis=0)).max(axis=1)
    j2 = float(d2[k - 2:k].max())
    nb2 = np.concatenate([d2[max(0, k - 962):k - 2], d2[k:k + 960]])
    r_pre = float(np.sqrt(np.mean(x[k - 960:k] ** 2)))
    r_post = float(np.sqrt(np.mean(x[k:k + 960] ** 2)))
    r_nb = float(np.sqrt(np.mean(x ** 2)))
    ok = ((jump <= 1.25 * float(nb.max()) + 3 * tol + 2e-4 and j2 <= 1.25 * float(nb2.max()) + 4 * tol + 2e-4)
          or jump <= (gmax[1] if r_post > 3.0 * r_pre else gmax[0]))
    return dict(jump=round(jump, 5), nb_max_diff=round(float(nb.max()), 5),
                d2=round(j2, 5), nb_max_d2=round(float(nb2.max()), 5),
                rms20_pre_db=round(sc.to_db(r_pre), 1), rms20_post_db=round(sc.to_db(r_post), 1),
                rms100_db=round(sc.to_db(r_nb), 1), ok=bool(ok))


def _write(name, x):
    import soundfile as sf
    p = os.path.join(TMP_DIR, 'wav', name + '.wav')
    sf.write(p, x, SR, subtype='PCM_24')
    return p


def build_track(tid, stats=False):
    t0 = time.time()
    s = TRACKS[tid]()
    r = render(s, stats)
    N, I = r['N'], r['I']
    H = r['L'] if s.hold else N
    os.makedirs(os.path.join(TMP_DIR, 'wav'), exist_ok=True)
    os.makedirs(OUT_DIR, exist_ok=True)
    target, ceil_db = TARGET_LUFS, -3.0
    rep = {}
    for attempt in range(4):
        intro, body, end = master(s, r, target, ceil_db)
        z = np.zeros((PAD, 2), dtype=F32)
        pre = body[H - PAD:H] if s.hold else body[-PAD:]
        srcs = {'': np.concatenate([pre, body, body[:PAD]]),
                '.intro': np.concatenate([z, intro, body[:PAD]]),
                '.end': np.concatenate([body[-PAD:], end, z])}
        dec, offs, lens, tps = {}, {}, {}, {}
        for suf, x in srcs.items():
            wav = _write(tid + suf, x)
            m4a = os.path.join(OUT_DIR, tid + suf + '.m4a')
            sc.ff_encode(wav, m4a)
            d = sc.ff_decode(m4a)
            dec[suf] = d
            offs[suf] = sc.find_offset(x, d)
            lens[suf] = (len(x), len(d))
            tps[suf] = sc.ff_loudness(m4a)[1]
        li, tp = sc.ff_loudness(os.path.join(OUT_DIR, tid + '.m4a'), PAD, PAD + N)
        worst = max(tp, *tps.values())
        rep = dict(lufs=li, truePeak=tp, tp_files={k or 'body': v for k, v in tps.items()},
                   attempts=attempt + 1)
        if abs(li - TARGET_LUFS) <= 0.05 and worst <= -2.0:
            break
        target += TARGET_LUFS - li
        if worst > -2.0:
            ceil_db -= (worst + 2.0) + 0.3
    cb = dec[''][PAD + offs['']:PAD + offs[''] + N]
    ci = dec['.intro'][PAD + offs['.intro']:PAD + offs['.intro'] + I]
    ce = dec['.end'][PAD + offs['.end']:PAD + offs['.end'] + len(end)]
    # codec fidelity on the engine window
    err = cb - body[:len(cb)]
    e_rms = math.sqrt(float(np.mean(err ** 2)))
    snr = 10 * math.log10(float(np.mean(body ** 2)) / (e_rms ** 2 + 1e-20))
    # seam tolerance: separate AAC files carry uncorrelated codec noise at a
    # junction (tol), and a junction that is a note onset may step as much as
    # the ordinary onsets of this track do (gmax = 99.99th pct of |diff|)
    # (for a junction that is itself an attack, >10 dB level step: the largest in-body step)
    dd = np.abs(np.diff(cb, axis=0)).max(axis=1)
    gmax = (float(np.percentile(dd, 99.99)), float(dd.max()))
    sk = dict(tol=e_rms, gmax=gmax)
    seams = dict(intro_body=_seam(ci, cb, **sk), body_end=_seam(cb, ce, **sk))
    if s.hold:
        seams['hold_loop'] = _seam(cb[:H], cb, **sk)
        seams['body_loop_info'] = _seam(cb, cb, **sk)
    else:
        seams['body_loop'] = _seam(cb, cb, **sk)
    # the same junctions in the un-encoded source (construction check)
    src_seams = dict(intro_body=_seam(intro, body), body_end=_seam(body, end),
                     loop=_seam(body[:H], body))
    ph4 = int(round(4 * r['bar']))
    rise_db = [round(sc.to_db(np.sqrt(np.mean(body[i:i + ph4] ** 2))), 1) for i in range(0, N - ph4 + 1, ph4)]
    st = sc.spectral_stats(body)
    nb = s.bars
    bar_db = [round(sc.to_db(np.sqrt(np.mean(body[int(i * r['bar']):int((i + 1) * r['bar'])] ** 2))), 1)
              for i in range(nb)]
    sizes = {k or 'body': os.path.getsize(os.path.join(OUT_DIR, tid + k + '.m4a')) for k in srcs}
    dur_probe = sc.ff_duration(os.path.join(OUT_DIR, tid + '.m4a'))
    rep.update(id=tid, offsets={k or 'body': v for k, v in offs.items()},
               lens={k or 'body': v for k, v in lens.items()}, seams=seams,
               codec_snr_db=round(snr, 1), stats=st, bar_db=bar_db, sizes=sizes,
               src_seams_ok={k: v['ok'] for k, v in src_seams.items()}, phrase_db=rise_db,
               rise_monotonic=bool(all(b > a for a, b in zip(rise_db[s.hold // 4 - 1:], rise_db[s.hold // 4:]))) if s.hold else None,
               probe_duration=dur_probe, expect_duration=(N + 2 * PAD) / SR,
               end_tail_last_db=round(sc.to_db(np.abs(ce[-480:]).max()), 1),
               intro_head_db=round(sc.to_db(np.abs(ci[:240]).max()), 1),
               clip=bool(max(np.abs(d).max() for d in dec.values()) >= 0.999),
               render_s=round(time.time() - t0, 1))
    item = {
        'id': tid, 'kind': 'music', 'title': s.title, 'file': 'music/%s.m4a' % tid,
        'mood': [s.mood], 'bpm': s.bpm, 'key': s.key.name, 'beatsPerBar': 4, 'bars': s.bars,
        'bodySeconds': round(N / SR, 6), 'bodySamples': N, 'padSamples': PAD, 'sampleRate': SR,
        'phraseBars': s.phrase, 'playMode': 'rise' if s.hold else 'loop', 'holdBars': s.hold,
        'intro': {'file': 'music/%s.intro.m4a' % tid, 'bars': s.intro_bars,
                  'seconds': round(I / SR, 6), 'samples': I, 'padSamples': PAD},
        'end': {'file': 'music/%s.end.m4a' % tid, 'bars': s.end_bars,
                'seconds': round(len(end) / SR, 6), 'samples': int(len(end)), 'padSamples': PAD},
        'energy': s.energy, 'lufs': round(li, 1), 'truePeak': round(tp, 1), 'tags': s.tags,
        'generator': {'script': 'assets_audio/gen/gen_music.py', 'seed': s.seed, 'sha': code_sha()},
        'license': {'type': 'original', 'spdx': 'CC0-1.0',
                    'author': 'Pikara Science Studio (procedurally synthesised by gen_music.py)',
                    'proof': 'assets_audio/gen/gen_music.py --only %s (seed %d)' % (tid, s.seed)},
    }
    if any(offs.values()):
        item['codecDelaySamples'] = offs['']
    return item, rep


def code_sha():
    h = hashlib.sha256()
    for f in ('gen_music.py', 'synth_core.py'):
        with open(os.path.join(HERE, f), 'rb') as fh:
            h.update(fh.read())
    return h.hexdigest()[:16]


def spectro(tid):
    import soundfile as sf
    import subprocess
    os.makedirs(os.path.join(TMP_DIR, 'png'), exist_ok=True)
    with open(PART, encoding='utf-8') as fh:
        it = {x['id']: x for x in json.load(fh)['items']}[tid]
    b = sc.ff_decode(os.path.join(OUT_DIR, tid + '.m4a'))[PAD:PAD + it['bodySamples']]
    i = sc.ff_decode(os.path.join(OUT_DIR, tid + '.intro.m4a'))[PAD:PAD + it['intro']['samples']]
    e = sc.ff_decode(os.path.join(OUT_DIR, tid + '.end.m4a'))[PAD:PAD + it['end']['samples']]
    k = 8 * SR
    asm = np.concatenate([i, b[:k], b[-k:], e])
    for name, x in (('body', b), ('asm', asm)):
        w = os.path.join(TMP_DIR, 'wav', '%s.%s.spec.wav' % (tid, name))
        sf.write(w, x, SR, subtype='PCM_16')
        subprocess.run(['ffmpeg', '-y', '-v', 'error', '-i', w, '-lavfi',
                        'showspectrumpic=s=1600x500:legend=0:scale=log:stop=8000',
                        os.path.join(TMP_DIR, 'png', '%s.%s.png' % (tid, name))], check=True)


# ==========================================================================
# the 24 tracks
# ==========================================================================
TRACKS = {}


def track(fn):
    TRACKS[fn.__name__] = fn
    return fn


def end_pad(st, s, tones, bars=None, vel=0.85):
    chord(st, 0, tones, (bars or s.end_bars) * 4, vel, gap=0.5, start=s.E)


# ---- tech_electronic -----------------------------------------------------
@track
def tech_electronic_01():
    s = Song('tech_electronic_01', '電路脈動 Circuit Flow', 'A minor', 120, 24, 1201, 0.6,
             ['four-on-floor', 'arp', 'saw-bass', 'supersaw-pad'], rt=1.8)
    k = s.key
    kick = s.stem('kick', d_kick, -11, intro=(0.75, 0.7))
    hat = s.stem('hat', d_hat, -25, pan=0.25, intro=(0.5, 1.0))
    oh = s.stem('ohat', d_hat, -27, pan=-0.2, p=dict(open=True), intro=(0.5, 1.0))
    clap = s.stem('clap', d_clap, -20, rev=0.25, intro=(0.6, 1.0))
    bass = s.stem('bass', i_sawbass, -17, duck=0.55, p=dict(cut=600.), intro=(0.25, 1.5))
    ar = s.stem('arp', i_pluck, -17, dly=0.4, dly_beats=0.75, rev=0.2, spread=0.55, p=dict(cut=2400.))
    pad = s.stem('pad', i_superpad, -22, rev=0.35, duck=0.45, p=dict(cut=1400.))
    s.duck_beats = list(range(s.E))
    A, B = [0, 5, 2, 6], [3, 5, 0, 6]
    form = [(A, 2), (A, 3), (B, 3), (A, 1), (A, 3), (B, 3)]
    o1 = [0, 2, 1, 3, 2, 1, 3, 2, 0, 2, 1, 3, 4, 3, 2, 1]
    o2 = [0, 1, 2, 3, 4, 3, 2, 1]
    acc = [1, .6, .75, .6, .9, .6, .75, .65]
    for ph, (prog, lv) in enumerate(form):
        for i, dg in enumerate(prog):
            b = ph * 4 + i
            tones = k.voiced(dg, 57, 3)
            chord(pad, b, tones + [tones[0] + 12], 4, 0.8)
            root = k.root(dg, 33)
            at = k.arp(dg, 60, 4)
            if lv >= 2:
                P(kick, b, 'x---x---x---x---')
                P(hat, b, '--x---x---x---x-' if lv == 2 else '.-x..-x..-x..-xo')
                P(clap, b, '----x-------x---', vel=0.8)
                bassline(bass, b, '--r-r-r---r-r-ro' if i % 2 else '--r-r-r---r-r-r-', root, k.fifth(dg))
                arp(ar, b, at, o1 if ph % 2 == 0 else o1[::-1], 16, 0.8, 0.8, acc)
                if lv >= 3:
                    P(oh, b, '------x-------x-', dur=0.5)
            else:
                P(hat, b, '--o---o---o---o-')
                bassline(bass, b, 'r=======----r=--', root, vel=0.8)
                arp(ar, b, at, o2, 8, 0.8, 0.7, acc)
            if i == 3:
                P(kick, b, '--------------o-' if lv >= 2 else '------------o-o-', vel=0.8)
                P(clap, b, '-------------o-o', vel=0.6)
    t = k.voiced(0, 57, 3)
    end_pad(pad, s, t + [t[0] + 12])
    kick.add(s.E, vel=1.0)
    bass.add(s.E, k.root(0, 33), 3.0)
    oh.add(s.E, dur=1, vel=0.9)
    for i, nn in enumerate(k.arp(0, 57, 6)):
        ar.add(s.E + i * 0.25, nn, 0.5, 0.85 - i * 0.05)
    return s


@track
def tech_electronic_02():
    s = Song('tech_electronic_02', '資料流 Data Stream', 'D dorian', 100, 20, 1202, 0.5,
             ['half-time', 'fm-bass', 'bell-arp', 'glitch-hats'], rt=2.4, riser=('rev', -19.0))
    k = s.key
    rng = s.rng
    kick = s.stem('kick', d_kick, -11, p=dict(f0=130., f1=45., ta=0.26), intro=(0.75, 0.7))
    sn = s.stem('snare', d_snare, -15, rev=0.3, p=dict(tone=170., tn=0.12), intro=(0.6, 1.0))
    hat = s.stem('hat', d_hat, -26, spread=0.6, intro=(0.4, 1.0))
    bass = s.stem('bass', i_fmbass, -16, intro=(0.3, 1.5))
    bell = s.stem('bell', i_bell, -22, dly=0.45, dly_beats=0.75, dly_fb=0.45, rev=0.35, spread=0.5,
                  p=dict(t60=0.9, ratio=3.0, idx=1.2))
    pad = s.stem('pad', i_warmpad, -20, rev=0.4, chorus=(0.4, 2.5, 0.5), p=dict(cut=1100.))
    A, B = [0, 3, 0, 3], [6, 3, 0, 0]
    form = [(A, 2), (A, 3), (B, 2), (A, 3), (B, 3)]
    for ph, (prog, lv) in enumerate(form):
        for i, dg in enumerate(prog):
            b = ph * 4 + i
            tones = k.voiced(dg, 55, 4 if lv >= 3 else 3)
            chord(pad, b, tones, 4, 0.8)
            root = k.root(dg, 36)
            P(kick, b, 'x---------x-----' if i % 2 == 0 else 'x--x------x-----')
            P(sn, b, '--------x-------')
            # glitchy hats: 16ths with seeded ratchets and drop-outs
            for st16 in range(16):
                q = rng.random()
                if q < 0.14:
                    continue
                v = (0.9 if st16 % 4 == 2 else 0.5) * (0.7 + 0.3 * rng.random())
                if q > 0.86 and lv >= 2:
                    for j in range(2 if q < 0.94 else 4):
                        hat.add(b * 4 + st16 * 0.25 + j * (0.125 if q < 0.94 else 0.0625), 60, 0.1, v * (0.9 - 0.12 * j))
                else:
                    hat.add(b * 4 + st16 * 0.25, 60, 0.2, v)
            bassline(bass, b, 'R==--r-r--r=--5-' if i % 2 == 0 else 'R==---r=r---o-r-', root, k.fifth(dg))
            at = k.arp(dg, 67, 5, 3)
            order = [0, 2, 1, 3, None, 2, 4, 1] if lv >= 3 else [0, None, 2, None, 1, None, 3, None]
            arp(bell, b, at, order, 8, 0.9, 0.75)
            if i == 3:
                P(sn, b, '-------------.oo', vel=0.7)
    end_pad(pad, s, k.voiced(0, 55, 4))
    kick.add(s.E)
    bass.add(s.E, k.root(0, 36), 2.5)
    for i, nn in enumerate(k.arp(0, 67, 4)):
        bell.add(s.E + i * 0.5, nn, 1.0, 0.8, t60=2.2)
    return s


@track
def tech_electronic_03():
    s = Song('tech_electronic_03', '超頻 Overclock', 'F# minor', 128, 24, 1203, 0.7,
             ['driving', '16th-sequence', 'sidechain'], rt=1.6)
    k = s.key
    kick = s.stem('kick', d_kick, -10.5, p=dict(f0=160., f1=50., ta=0.17), intro=(0.75, 0.7))
    hat = s.stem('hat', d_hat, -26, pan=0.3, intro=(0.5, 1.0))
    sn = s.stem('snare', d_snare, -17, rev=0.2, p=SN_TIGHT, intro=(0.6, 1.0))
    sub = s.stem('sub', i_sub, -16, duck=0.7, intro=(0.3, 1.5))
    seq = s.stem('seq', i_sawbass, -15, duck=0.5, dly=0.2, dly_beats=0.75, rev=0.12,
                 p=dict(cut=1500., q=2.0, env=0.07, sub=0.0, sus=0.3),
                 auto_lp=lambda b: 900.0 + 2600.0 * (0.5 - 0.5 * np.cos(TAU * b / 32.0)))
    pad = s.stem('pad', i_superpad, -21, rev=0.3, duck=0.75, p=dict(cut=1700., att=0.05))
    lead = s.stem('lead', i_softlead, -18, dly=0.35, dly_beats=1.5, rev=0.3, duck=0.3, p=dict(cut=2000.))
    s.duck_beats = list(range(s.E))
    A, B = [0, 0, 5, 6], [3, 3, 5, 6]
    form = [(A, 2), (A, 3), (B, 3), (A, 2), (B, 3), (A, 3)]
    pat = [0, 0, 7, 0, 3, 0, 7, 0, 0, 10, 0, 7, 0, 3, 7, 12]   # semitone-free: realised via degrees below
    dpat = [0, 0, 4, 0, 2, 0, 4, 0, 0, 6, 0, 4, 0, 2, 4, 7]    # scale-degree offsets above chord root
    motif = gen_motif(np.random.default_rng(31203), 2, 2, 0.45, 4, 0, 8)
    m4 = join((motif, 0), (vary(s.rng, motif), 8))
    for ph, (prog, lv) in enumerate(form):
        if lv >= 3:
            mel(lead, k, ph * 4, m4, prog, 4, 0.8)
        for i, dg in enumerate(prog):
            b = ph * 4 + i
            tones = k.voiced(dg, 54, 3)
            chord(pad, b, tones + [tones[1] + 12], 4, 0.8)
            P(kick, b, 'x---x---x---x---')
            P(hat, b, 'o.x.o.x.o.x.o.x.' if lv >= 3 else '--x---x---x---x-')
            P(sn, b, '----x-------x---')
            sub.add(b * 4, k.root(dg, 30), 3.8, 0.9)
            for j, d in enumerate(dpat):
                if lv < 3 and j % 4 == 3:
                    continue
                seq.add(b * 4 + j * 0.25, k.n(dg + d, 3) - (12 if k.n(dg, 3) > 60 else 0), 0.2, 0.9 if j % 4 == 0 else 0.7)
            if i == 3:
                P(sn, b, '----------o-oooo' if ph % 2 else '------------o-oo', vel=0.7)
    t = k.voiced(0, 54, 3)
    end_pad(pad, s, t + [t[1] + 12])
    kick.add(s.E)
    sub.add(s.E, k.root(0, 30), 3.0)
    seq.add(s.E, k.n(0, 2), 1.0, 1.0)
    lead.add(s.E, k.n(7, 3), 3.0, 0.8)
    return s


# ---- cinematic_epic ------------------------------------------------------
@track
def cinematic_epic_01():
    s = Song('cinematic_epic_01', '巨人崛起 Rise of Giants', 'D minor', 90, 16, 2101, 0.85,
             ['taiko', 'string-ostinato', 'brass'], rt=3.0, tail=7.0, riser=('rev', -17.0))
    k = s.key
    tk = s.stem('taiko', d_taiko, -11, rev=0.3, intro=(0.5, 0.8))
    tl = s.stem('taiko_lo', d_taiko, -12, rev=0.3, pan=-0.2, p=dict(f0=85., f1=46., ta=0.6), intro=(0.75, 0.8))
    cr = s.stem('crash', d_crash, -24, rev=0.4, p=dict(tau=0.9, hi=7000.), intro=(0.9, 1))
    osti = s.stem('ostinato', i_strings, -15, rev=0.3, p=dict(dec=0.16, cut=2600.), intro=(0.0, 2.0))
    lows = s.stem('lowstr', i_strings, -16, rev=0.3, p=dict(att=0.15, dec=0.6, sus=0.8, rel=0.4, cut=1200.))
    br = s.stem('brass', i_brass, -16, rev=0.4, pan=0.15, p=dict(cut=1300., att=0.35))
    ch = s.stem('choir', i_choir, -24, rev=0.45, p=dict(vowel='a', att=0.6))
    A, B = [0, 5, 2, 6], [3, 0, 5, 6]
    form = [(A, 2), (A, 3), (B, 2), (A, 3)]
    op = [0, 0, 4, 0, 7, 0, 4, 0, 0, 0, 4, 0, 7, 4, 2, 4]
    theme = [[0, 4, 3.5, True], [4, 5, 3.5, True], [8, 4, 2.0, True], [10, 2, 1.5, False], [12, 1, 3.0, True]]
    themeB = [[0, 7, 3.5, True], [4, 4, 3.5, True], [8, 5, 3.5, True], [12, 6, 1.5, True], [14, 4, 1.5, False]]
    for ph, (prog, lv) in enumerate(form):
        mel(br, k, ph * 4, themeB if prog is B else theme, prog, 3, 0.85)
        for i, dg in enumerate(prog):
            b = ph * 4 + i
            for j, d in enumerate(op):
                osti.add(b * 4 + j * 0.25, k.n(dg + d, 3 if dg < 4 else 2), 0.2, 1.0 if j % 4 == 0 else 0.7)
            lows.add(b * 4, k.root(dg, 36), 3.7, 0.9)
            lows.add(b * 4, k.root(dg, 36) + 12, 3.7, 0.6)
            P(tk, b, 'x--o--o-x--o--o-' if lv >= 3 else 'x-----o-x-----o-')
            P(tl, b, 'x-------x-------' if i % 2 == 0 else 'x-------x-----oo')
            if lv >= 3:
                chord(ch, b, k.voiced(dg, 60, 3), 4, 0.8)
            if i == 0:
                cr.add(b * 4, vel=0.9)
            if i == 3:
                P(tk, b, '------------oooo', vel=0.85)
    tl.add(s.E)
    tk.add(s.E)
    cr.add(s.E)
    for nn in k.voiced(0, 48, 3):
        br.add(s.E, nn, 6.0, 0.8)
    end_pad(ch, s, k.voiced(0, 60, 3))
    lows.add(s.E, k.root(0, 36), 7.0, 0.9)
    osti.add(s.E, k.n(0, 3), 0.3, 1.0)
    return s


@track
def cinematic_epic_02():
    s = Song('cinematic_epic_02', '星辰聖殿 Cathedral of Stars', 'C minor', 72, 16, 2102, 0.7,
             ['majestic', 'choir', 'big-hits', 'slow'], rt=3.6, tail=8.0, riser=('rev', -18.0), intro=1)
    k = s.key
    boom = s.stem('boom', d_boom, -12, rev=0.3, intro=(0.9, 1))
    tk = s.stem('taiko', d_taiko, -14, rev=0.35, p=dict(f0=90., f1=48., ta=0.7), intro=(0.6, 0.8))
    ch = s.stem('choir', i_choir, -19, rev=0.5, p=dict(vowel='o', att=0.8, rel=1.2))
    st_ = s.stem('strings', i_strings, -18, rev=0.4, p=dict(att=0.5, dec=0.8, sus=0.85, rel=0.8, cut=1800.))
    br = s.stem('brass', i_brass, -17, rev=0.45, p=dict(att=0.5, cut=1100., rel=0.6))
    bell = s.stem('bell', i_bell, -22, rev=0.5, dly=0.25, dly_beats=1.5, p=dict(ratio=2.0, idx=1.0, t60=3.0))
    sub = s.stem('sub', i_sub, -18, p=dict(att=0.08, rel=0.5))
    A, B = [0, 5, 3, 6], [5, 6, 0, 0]
    form = [(A, 2), (A, 3), (B, 3), (A, 3)]
    theme = [[0, 2, 3.0, True], [3, 3, 1.0, False], [4, 4, 4.0, True], [8, 5, 3.0, True], [11, 4, 1.0, False], [12, 3, 3.5, True]]
    themeB = [[0, 7, 4.0, True], [4, 6, 3.0, True], [7, 5, 1.0, False], [8, 4, 7.0, True]]
    for ph, (prog, lv) in enumerate(form):
        if lv >= 3:
            mel(br, k, ph * 4, themeB if prog is B else theme, prog, 3, 0.85)
        for i, dg in enumerate(prog):
            b = ph * 4 + i
            chord(ch, b, k.voiced(dg, 55, 3), 4, 0.8, gap=0.4)
            t = k.voiced(dg, 48, 3)
            chord(st_, b, [t[0], t[2], t[1] + 12], 4, 0.8, gap=0.4)
            sub.add(b * 4, k.root(dg, 31), 3.6, 0.9)
            if i % 2 == 0:
                boom.add(b * 4, vel=1.0 if i == 0 else 0.7)
            P(tk, b, '--------o-----o-' if lv < 3 else 'x-----o-o-----oo', vel=0.9)
            if lv == 2 or prog is B:
                bell.add(b * 4 + 2, k.n(k.snap(4, dg), 4), 2.0, 0.7)
                bell.add(b * 4 + 3, k.n(k.snap(7, dg), 4), 2.0, 0.55)
    boom.add(s.E)
    tk.add(s.E)
    end_pad(ch, s, k.voiced(0, 55, 3))
    t = k.voiced(0, 48, 3)
    end_pad(st_, s, [t[0], t[2], t[1] + 12])
    br.add(s.E, k.n(0, 3), 6.0, 0.8)
    br.add(s.E, k.n(4, 3), 6.0, 0.6)
    sub.add(s.E, k.root(0, 31), 6.0)
    bell.add(s.E, k.n(7, 4), 3.0, 0.8)
    return s


@track
def cinematic_epic_03():
    s = Song('cinematic_epic_03', '混合脈衝 Hybrid Pulse', 'E minor', 110, 24, 2103, 0.8,
             ['hybrid', 'ostinato', 'pulse-bass'], rt=2.6, tail=7.0)
    k = s.key
    kick = s.stem('kick', d_kick, -10.5, rev=0.12, p=KICK_BIG, intro=(0.75, 0.7))
    sn = s.stem('snare', d_snare, -13, rev=0.4, p=SN_BIG, intro=(0.75, 0.7))
    hat = s.stem('tick', d_shaker, -27, pan=0.3, intro=(0.4, 1))
    bass = s.stem('pulse', i_sawbass, -18, duck=0.3, p=dict(cut=500., env=0.09, sus=0.4), intro=(0.2, 1.5))
    osti = s.stem('ostinato', i_strings, -17, rev=0.3, spread=0.3, p=dict(dec=0.13, cut=2800.))
    br = s.stem('braam', i_brass, -17, rev=0.4, p=dict(att=0.6, cut=900., rel=0.5))
    pad = s.stem('pad', i_superpad, -24, rev=0.4, p=dict(cut=1500., att=0.8))
    cr = s.stem('crash', d_crash, -25, rev=0.4, p=dict(tau=0.8, hi=7000.), intro=(0.9, 1))
    s.duck_beats = [b * 4 + x for b in range(s.bars) for x in (0, 2.5)]
    A, B = [0, 0, 5, 3], [0, 6, 5, 4]
    form = [(A, 2), (A, 3), (B, 3), (A, 1), (B, 3), (A, 3)]
    op = [0, 2, 4, 2, 0, 2, 4, 7, 0, 2, 4, 2, 7, 4, 2, 4]
    for ph, (prog, lv) in enumerate(form):
        for i, dg in enumerate(prog):
            b = ph * 4 + i
            root = k.root(dg, 28)
            bassline(bass, b, 'r-r-r-r-r-r-r-ro', root, vel=0.9 if lv > 1 else 0.7)
            if lv >= 2:
                P(kick, b, 'x---------x-----' if i % 2 == 0 else 'x-----x---x-----')
                P(sn, b, '--------x-------')
                P(hat, b, 'o.o.o.o.o.o.o.o.')
                for j, d in enumerate(op):
                    osti.add(b * 4 + j * 0.25, k.n(dg + d, 3), 0.2, 1.0 if j % 4 == 0 else 0.68)
            else:
                P(hat, b, 'o---o---o---o---')
                for j, d in enumerate(op[::2]):
                    osti.add(b * 4 + j * 0.5, k.n(dg + d, 3), 0.3, 0.75)
            if lv >= 3:
                t = k.voiced(dg, 59, 3)
                chord(pad, b, t, 4, 0.8)
                br.add(b * 4, k.root(dg, 40), 3.6, 0.85)
                br.add(b * 4, k.root(dg, 40) + k.fifth(dg), 3.6, 0.6)
            if i == 0 and lv >= 2:
                cr.add(b * 4, vel=0.8)
            if i == 3:
                P(sn, b, '------------o-oo', vel=0.7)
                P(kick, b, '-------------o--', vel=0.8)
    kick.add(s.E)
    sn.add(s.E, vel=0.8)
    cr.add(s.E)
    bass.add(s.E, k.root(0, 28), 4.0)
    br.add(s.E, k.root(0, 40), 6.0, 0.9)
    br.add(s.E, k.root(0, 40) + 7, 6.0, 0.6)
    end_pad(pad, s, k.voiced(0, 59, 3))
    osti.add(s.E, k.n(0, 3), 0.3)
    return s


# ---- suspense ------------------------------------------------------------
@track
def suspense_01():
    s = Song('suspense_01', '暗廊 Dark Corridor', 'A phrygian', 70, 16, 3101, 0.35,
             ['drone', 'ticking', 'sparse-hits'], rt=3.4, tail=7.0, riser=('soft', -24.0))
    k = s.key
    dr = s.stem('drone', i_drone, -16, rev=0.3, p=dict(cut=260.))
    s.bed('wind', bed_wind, -31)
    tick = s.stem('tick', d_tick, -27, pan=0.25, rev=0.25, intro=(0.3, 1))
    tock = s.stem('tock', d_tick, -27, pan=-0.25, rev=0.25, p=dict(f=1500.), intro=(0.3, 1))
    hit = s.stem('fmhit', i_fmhit, -17, rev=0.6, dly=0.3, dly_beats=1.5, intro=(0.9, 1))
    pad = s.stem('cluster', i_sinepad, -24, rev=0.5, p=dict(att=1.5, rel=2.0))
    sub = s.stem('thump', d_kick, -14, p=KICK_HEART, rev=0.2, intro=(0.8, 1))
    sw = s.stem('swell', i_rev, -24, rev=0.5, intro=(0.0, 2.0))
    prog = [0, 0, 1, 0, 0, 0, 6, 0, 0, 0, 1, 0, 6, 6, 1, 0]
    for b in range(16):
        dg = prog[b]
        if b % 2 == 0:
            dr.add(b * 4, k.n(0, 1), 7.2, 0.9)
            dr.add(b * 4, k.n(4, 1), 7.2, 0.5)
        t = k.voiced(dg, 57, 3)
        chord(pad, b, [t[0], t[1], t[1] + (2 if dg == 0 else 1), t[2]] if False else t, 4, 0.7, gap=0.6)
        pad.add(b * 4 + 1, k.n(dg + 8, 3), 2.5, 0.4)
        P(tick, b, 'o---o---o---o---', vel=0.8)
        P(tock, b, '--o---o---o---o-', vel=0.6)
        if b % 4 in (1, 3):
            sub.add(b * 4, vel=0.9)
            sub.add(b * 4 + 0.66, vel=0.6)
        if b % 4 == 0:
            hit.add(b * 4, k.n(0, 3) if b % 8 == 0 else k.n(1, 3), 1.0, 0.9)
        if b % 4 == 2:
            hit.add(b * 4 + 2.5, k.n(4, 3), 1.0, 0.55)
        if b % 4 == 3:
            sw.add(b * 4 + 1, k.n(0, 4), 3.0, 0.8, src='pad')
    hit.add(s.E, k.n(0, 2), 1.0, 1.0, t60=3.5)
    sub.add(s.E)
    dr.add(s.E, k.n(0, 1), 5.0, 0.9)
    end_pad(pad, s, [k.n(0, 3), k.n(4, 3), k.n(7, 3)])
    return s


@track
def suspense_02():
    s = Song('suspense_02', '脈搏 Pulse Check', 'C# minor', 96, 16, 3102, 0.5,
             ['pulse-bass', 'heartbeat', 'tremolo-strings'], rt=2.6, tail=6.5, riser=('soft', -22.0))
    k = s.key
    hb = s.stem('heart', d_kick, -12, p=KICK_HEART, intro=(0.5, 1))
    bass = s.stem('bass', i_sawbass, -18, p=dict(cut=330., env=0.12, sub=0.8), intro=(0.0, 1.5))
    tr = s.stem('trem', i_tremstr, -24, rev=0.45, hpf=400., p=dict(rate=96 / 60 * 6, cut=3200.))
    pn = s.stem('piano', i_piano, -17, rev=0.45, dly=0.25, dly_beats=1.5, p=dict(bright=0.35), intro=(0.6, 1))
    rim = s.stem('rim', d_rim, -25, pan=0.3, rev=0.3, dly=0.3, dly_beats=0.75, intro=(0.4, 1))
    pad = s.stem('pad', i_warmpad, -24, rev=0.4, p=dict(cut=700.))
    A, B = [0, 0, 5, 5], [0, 0, 3, 4]
    form = [(A, 1), (B, 2), (A, 2), (B, 3)]
    for ph, (prog, lv) in enumerate(form):
        for i, dg in enumerate(prog):
            b = ph * 4 + i
            r_ = k.n(dg, 1) if k.n(dg, 1) >= 37 else k.n(dg, 2)
            r_ = k.root(dg, 32)
            nb = [0, 0, 0, 0, 0, 0, 1, 0] if i % 2 else [0, 0, 0, 0, 0, 0, 0, -1]
            for j, d in enumerate(nb):
                od, _ = dg + d, 0
                nn = r_ + (k.n(od, 2) - k.n(dg, 2))
                bass.add(b * 4 + j * 0.5, nn, 0.4, 0.95 if j % 2 == 0 else 0.7)
            hb.add(b * 4, vel=1.0)
            hb.add(b * 4 + 0.5, vel=0.6)
            if lv >= 2:
                hb.add(b * 4 + 2, vel=0.9)
                hb.add(b * 4 + 2.5, vel=0.5)
            t = k.voiced(dg, 73, 3)
            tr.add(b * 4, t[0], 3.8, 0.7)
            tr.add(b * 4, t[2], 3.8, 0.55 if lv >= 2 else 0.0001)
            chord(pad, b, k.voiced(dg, 54, 3), 4, 0.7)
            P(rim, b, '------o-------.-' if i % 2 == 0 else '---.--o---------', vel=0.8)
            if lv >= 2 and i % 2 == 0:
                pn.add(b * 4 + 1, k.n(k.snap(2, dg), 3), 2.0, 0.8)
                pn.add(b * 4 + 2.5, k.n(k.snap(4, dg), 3), 2.0, 0.6)
            if lv >= 3 and i % 2 == 1:
                pn.add(b * 4 + 0.5, k.n(k.snap(7, dg), 3), 1.5, 0.7)
                pn.add(b * 4 + 3, k.n(k.snap(6, dg) - 0, 3), 1.0, 0.5)
    hb.add(s.E)
    bass.add(s.E, k.root(0, 32), 3.5)
    pn.add(s.E, k.n(0, 2), 4.0, 0.9)
    pn.add(s.E, k.n(4, 2), 4.0, 0.6)
    pn.add(s.E + 0.02, k.n(7, 2), 4.0, 0.6)
    t = k.voiced(0, 73, 3)
    tr.add(s.E, t[0], 5.0, 0.6)
    end_pad(pad, s, k.voiced(0, 54, 3))
    return s


@track
def suspense_03():
    s = Song('suspense_03', '空蕩實驗室 Empty Lab', 'E minor', 60, 16, 3103, 0.3,
             ['ambient', 'clusters', 'clock', 'reverse-swells'], rt=3.8, tail=8.0, riser=(None, 0))
    k = s.key
    s.bed('air', lambda n, rng: bed_wind(n, rng, 200., 1200.), -34)
    dr = s.stem('drone', i_sinepad, -20, rev=0.3, p=dict(att=2.0, rel=2.5, h2=0.3))
    cl = s.stem('cluster', i_sinepad, -22, rev=0.55, p=dict(att=1.8, rel=2.5))
    tick = s.stem('clock', d_tick, -28, rev=0.3, pan=0.15, p=dict(f=2000.), intro=(0.0, 1))
    tock = s.stem('clock2', d_tick, -30, rev=0.3, pan=0.15, p=dict(f=1400.), intro=(0.0, 1))
    pn = s.stem('piano', i_piano, -19, rev=0.55, dly=0.4, dly_beats=1.5, dly_fb=0.5, p=dict(bright=0.3), intro=(0.5, 1))
    sw = s.stem('swell', i_rev, -22, rev=0.5)
    prog = [0, 0, 5, 5, 0, 0, 3, 3, 0, 0, 5, 5, 2, 2, 3, 6]
    rng = s.rng
    for b in range(16):
        dg = prog[b]
        if b % 2 == 0:
            dr.add(b * 4, k.n(0, 1), 7.0, 0.9)
            dr.add(b * 4, k.n(0, 2), 7.0, 0.5)
            t = k.voiced(dg, 59, 3)
            # cluster: triad + added 2nd / 4th a step above chord tones (in scale)
            cl_notes = t + [k.n(dg + 1, 4), k.n(dg + 3, 4)]
            for j, nn in enumerate(cl_notes):
                cl.add(b * 4 + j * 0.5, nn, 7.0 - j * 0.5, 0.7 - 0.06 * j)
        P(tick, b, 'o-o-', vel=0.8)
        P(tock, b, '-o-o', vel=0.8)
        if b % 2 == 1:
            sw.add(b * 4 + 1, k.n(k.snap(4, prog[(b + 1) % 16]), 4), 3.0, 0.7, src='bell')
        if b % 4 == 0:
            pn.add(b * 4 + 1, k.n(k.snap(4, dg), 4), 3.0, 0.8)
        if b % 4 == 2:
            pn.add(b * 4 + 2, k.n(k.snap(2, dg), 4), 3.0, 0.65)
            pn.add(b * 4 + 3.5, k.n(k.snap(1, dg), 4), 2.0, 0.5)
    dr.add(s.E, k.n(0, 1), 5.0)
    for j, nn in enumerate(k.voiced(0, 59, 3) + [k.n(1, 4)]):
        cl.add(s.E + j * 0.25, nn, 5.0, 0.7)
    pn.add(s.E, k.n(0, 2), 4.0, 0.9)
    pn.add(s.E, k.n(0, 3), 4.0, 0.7)
    tick.add(s.E)
    return s


# ---- light_humor ---------------------------------------------------------
@track
def light_humor_01():
    s = Song('light_humor_01', '好奇腳步 Curious Steps', 'C major', 112, 24, 4101, 0.5,
             ['pizzicato', 'marimba', 'bouncy'], rt=1.2, riser=(None, 0), tail=4.5)
    k = s.key
    kick = s.stem('kick', d_kick, -15, p=KICK_SOFT, intro=(0.75, 0.7))
    shk = s.stem('shaker', d_shaker, -25, pan=0.3, intro=(0.3, 1))
    rim = s.stem('wood', d_rim, -22, pan=-0.3, rev=0.15, p=dict(f=1100.), intro=(0.5, 1))
    bass = s.stem('bass', i_ks, -15, p=dict(t60=0.7, bright=0.25, lpf=900., hpf=35.), intro=(0.25, 1))
    pz = s.stem('pizz', i_ks, -15, rev=0.22, spread=0.4, p=dict(t60=0.4, bright=0.4, lpf=2400.), intro=(0.0, 1.2))
    mar = s.stem('marimba', i_tine, -13, rev=0.2, pan=-0.1, p=MARIMBA, intro=(0.5, 1))
    A, A2, B = [0, 3, 4, 0], [0, 5, 1, 4], [3, 0, 3, 4]
    form = [(A, 2), (A2, 3), (B, 3), (A, 2), (B, 3), (A2, 3)]
    rm = np.random.default_rng(34101)
    mA = gen_motif(rm, 2, 2, 0.7, 4, 0, 9)
    mB = gen_motif(rm, 2, 2, 0.6, 7, 2, 11)
    MA = join((mA, 0), (vary(rm, mA), 8))
    MB = join((mB, 0), (vary(rm, mB), 8))
    for ph, (prog, lv) in enumerate(form):
        if lv >= 3 or ph == 3:
            mel(mar, k, ph * 4, MB if prog is B else MA, prog, 4, 0.85)
        for i, dg in enumerate(prog):
            b = ph * 4 + i
            root = k.root(dg, 36)
            bassline(bass, b, 'R---5---R---5-r-' if i % 2 == 0 else 'R---5---R--r5---', root, k.fifth(dg) - 12 if root > 41 else k.fifth(dg), gate=0.7)
            t = k.voiced(dg, 60, 3)
            for off in (1, 3):
                for nn in t:
                    pz.add(b * 4 + off, nn, 0.3, 0.8)
            if lv >= 2:
                for nn in t[1:]:
                    pz.add(b * 4 + 2.5, nn, 0.3, 0.55)
            P(kick, b, 'x-------x-------')
            P(shk, b, 'o.o.o.o.o.o.o.o.' if lv >= 3 else 'o-o-o-o-o-o-o-o-')
            P(rim, b, '----o-------o--.' if i % 2 == 0 else '----o-----.-o---')
            if i == 3:
                arp(pz, b, k.arp(prog[3], 60, 6), [0, 1, 2, 3, 4, 5], 16, 0.8, 0.7, beats=1.0, start=3.0)
    bass.add(s.E, k.root(0, 36), 2.0)
    kick.add(s.E)
    for nn in k.voiced(0, 60, 3):
        pz.add(s.E, nn, 0.5, 0.9)
    for i, nn in enumerate(k.arp(0, 60, 4)):
        mar.add(s.E + i * 0.25, nn, 0.5, 0.8)
    mar.add(s.E + 2, k.n(7, 4), 1.0, 0.9)
    pz.add(s.E + 2, k.n(0, 3), 0.5, 0.9)
    bass.add(s.E + 2, k.root(0, 36), 2.0)
    return s


@track
def light_humor_02():
    s = Song('light_humor_02', '躡手躡腳 Sneaky Swing', 'F major', 126, 24, 4102, 0.55,
             ['swing', 'staccato', 'claps', 'whistle'], rt=1.3, swing=(1.0, 0.64), riser=(None, 0), tail=4.5)
    k = s.key
    kick = s.stem('kick', d_kick, -15, p=KICK_SOFT, intro=(0.75, 0.7))
    clap = s.stem('clap', d_clap, -19, rev=0.2, p=dict(hi=2600.), intro=(0.5, 1))
    ride = s.stem('hat', d_hat, -27, pan=0.3, p=dict(tau=0.04), intro=(0.25, 1))
    br = s.stem('brush', d_snare, -24, pan=-0.2, p=SN_BRUSH, intro=(0.5, 1))
    bass = s.stem('bass', i_ks, -15, p=dict(t60=0.6, bright=0.25, lpf=800., hpf=35.), intro=(0.0, 1))
    stc = s.stem('stacc', i_strings, -17, rev=0.2, p=dict(dec=0.1, cut=2200.), intro=(0.25, 1))
    wh = s.stem('whistle', i_whistle, -17, rev=0.3, dly=0.15, dly_beats=1.0, intro=(0.6, 1))
    A, B = [0, 5, 1, 4], [3, 0, 1, 4]
    form = [(A, 2), (A, 3), (B, 3), (A, 2), (B, 3), (A, 3)]
    rm = np.random.default_rng(34102)
    mA = gen_motif(rm, 2, 2, 0.65, 2, 0, 8)
    mB = gen_motif(rm, 2, 2, 0.55, 5, 1, 9)
    MA = join((mA, 0), (vary(rm, mA), 8))
    MB = join((mB, 0), (vary(rm, mB), 8))
    for ph, (prog, lv) in enumerate(form):
        if lv >= 3:
            mel(wh, k, ph * 4, MB if prog is B else MA, prog, 4, 0.85, gate=0.8)
        for i, dg in enumerate(prog):
            b = ph * 4 + i
            root = k.root(dg, 36)
            nxt = k.root(prog[(i + 1) % 4], 36)
            # walking bass: root, third, fifth, approach
            walk = [root, root + (k.pcs(dg)[1] - k.pcs(dg)[0]) % 12, root + k.fifth(dg), nxt + (2 if nxt < root else -2 if (nxt - 2 - k.pc) % 12 in k.sc else -1)]
            walk[3] = min((x for x in range(nxt - 3, nxt + 4) if (x - k.pc) % 12 in k.sc and x != nxt), key=lambda x: (abs(x - nxt), x))
            for j, nn in enumerate(walk):
                bass.add(b * 4 + j, nn, 0.7, 0.95 if j == 0 else 0.8)
            t = k.voiced(dg, 58, 3)
            for off in (1.5, 3.5) if lv >= 2 else (1.5,):
                for nn in t:
                    stc.add(b * 4 + off, nn, 0.25, 0.8)
            if i % 2 == 0:
                for nn in t:
                    stc.add(b * 4, nn, 0.25, 0.65)
            P(kick, b, 'x-------x-------' if i % 2 == 0 else 'x-------x-----o-')
            P(clap, b, '----x-------x---', vel=0.8)
            P(ride, b, 'o-.oo-.o')
            P(br, b, '--o---o-' if lv >= 3 else '------o-', vel=0.7)
            if i == 3:
                P(clap, b, '------------x-xx', vel=0.5)
    bass.add(s.E, k.root(0, 36), 1.5)
    kick.add(s.E)
    clap.add(s.E + 1, vel=0.7)
    for nn in k.voiced(0, 58, 3):
        stc.add(s.E, nn, 0.3, 0.9)
        stc.add(s.E + 2, nn, 0.3, 0.9)
    wh.add(s.E, k.n(4, 4), 0.5, 0.8)
    wh.add(s.E + 0.5, k.n(2, 4), 0.5, 0.7)
    wh.add(s.E + 2, k.n(7, 4), 1.2, 0.85)
    bass.add(s.E + 2, k.root(0, 36), 2.0)
    kick.add(s.E + 2)
    return s


@track
def light_humor_03():
    s = Song('light_humor_03', '陽光烏克麗麗 Sunny Uke', 'G major', 100, 20, 4103, 0.45,
             ['ukulele', 'glockenspiel', 'strum'], rt=1.4, riser=(None, 0), tail=5.0)
    k = s.key
    kick = s.stem('kick', d_kick, -15, p=KICK_SOFT, intro=(0.75, 0.7))
    snap = s.stem('snap', d_rim, -21, rev=0.2, pan=0.2, p=dict(f=2100.), intro=(0.5, 1))
    shk = s.stem('shaker', d_shaker, -26, pan=-0.3, intro=(0.3, 1))
    bass = s.stem('bass', i_sub, -17, p=dict(h2=0.25, rel=0.08), intro=(0.25, 1))
    uke = s.stem('uke', i_ks, -16.5, rev=0.2, chorus=(0.5, 1.2, 0.25), p=dict(t60=0.9, bright=0.4, lpf=2000., pick=0.3), intro=(0.0, 1.2))
    gl = s.stem('glock', i_tine, -20, rev=0.3, dly=0.2, dly_beats=1.0, pan=0.15, p=GLOCK, intro=(0.6, 1))
    A, B = [0, 4, 5, 3], [3, 0, 4, 4]
    form = [(A, 2), (A, 3), (B, 3), (A, 3), (B, 2)]
    rm = np.random.default_rng(34103)
    mA = gen_motif(rm, 2, 2, 0.5, 4, 0, 9)
    mB = gen_motif(rm, 2, 2, 0.45, 7, 2, 10)
    MA = join((mA, 0), (vary(rm, mA), 8))
    MB = join((mB, 0), (vary(rm, mB), 8))
    strum = [(0, 1, 0.9), (1, 1, 0.7), (1.5, -1, 0.5), (2.5, -1, 0.55), (3, 1, 0.75), (3.5, -1, 0.5)]
    for ph, (prog, lv) in enumerate(form):
        if lv >= 3:
            mel(gl, k, ph * 4, MB if prog is B else MA, prog, 4, 0.8)
        for i, dg in enumerate(prog):
            b = ph * 4 + i
            t = k.voiced(dg, 62, 3)
            notes = [t[0], t[1], t[2], t[0] + 12]
            for (off, d, v) in strum:
                seq_ = notes if d > 0 else notes[::-1][:3]
                for j, nn in enumerate(seq_):
                    uke.add(b * 4 + off + j * 0.035, nn, 0.45, v * (1.0 - 0.06 * j))
            root = k.root(dg, 38)
            bassline(bass, b, 'R=----r-R=--5=--', root, k.fifth(dg) - 12 if root > 43 else k.fifth(dg), gate=0.8)
            P(kick, b, 'x-----o-x-------')
            P(snap, b, '----x-------x---')
            P(shk, b, 'o.o.o.o.o.o.o.o.' if lv >= 3 else '--o---o---o---o-')
    kick.add(s.E)
    bass.add(s.E, k.root(0, 38), 3.0)
    t = k.voiced(0, 62, 3)
    for j, nn in enumerate([t[0], t[1], t[2], t[0] + 12]):
        uke.add(s.E + j * 0.06, nn, 4.0, 0.9, damp=False, t60=2.2)
    for i, nn in enumerate(k.arp(0, 67, 4)):
        gl.add(s.E + 1 + i * 0.25, nn, 1.0, 0.75)
    return s


# ---- retro_history -------------------------------------------------------
@track
def retro_history_01():
    s = Song('retro_history_01', '八位元年鑑 8-bit Almanac', 'C major', 140, 24, 5101, 0.6,
             ['chiptune', 'pulse-lead', 'triangle-bass', 'noise-drums'], rt=0.8, riser=(None, 0), tail=3.5, end=1)
    k = s.key
    kick = s.stem('kick', d_chipkick, -14, intro=(0.5, 0.7))
    sn = s.stem('snare', d_chipnoise, -17, p=dict(rate=7000., tau=0.06), intro=(0.5, 0.7))
    hat = s.stem('hat', d_chipnoise, -25, p=dict(rate=16000., tau=0.015), intro=(0.25, 1))
    bass = s.stem('tri', i_tribass, -15, intro=(0.0, 1))
    lead = s.stem('lead', i_pulse, -17, pan=-0.1, dly=0.12, dly_beats=0.75, p=dict(pw=0.25, vib=0.006, lpf=4200.), intro=(0.75, 1))
    harm = s.stem('arp', i_pulse, -23, pan=0.3, p=dict(pw=0.125, dec=0.08, sus=0.3, lpf=4500.), intro=(0.0, 1.2))
    A, B = [0, 4, 5, 3], [3, 4, 2, 5]
    form = [(A, 2), (A, 3), (B, 3), (A, 3), (B, 2), (A, 3)]
    rm = np.random.default_rng(35101)
    mA = gen_motif(rm, 2, 2, 0.75, 4, 0, 9, leap=0.25)
    mB = gen_motif(rm, 2, 2, 0.7, 7, 2, 11, leap=0.2)
    MA = join((mA, 0), (vary(rm, mA), 8))
    MB = join((mB, 0), (vary(rm, mB), 8))
    for ph, (prog, lv) in enumerate(form):
        if lv >= 3:
            mel(lead, k, ph * 4, MB if prog is B else MA, prog, 4, 0.85, gate=0.85)
        for i, dg in enumerate(prog):
            b = ph * 4 + i
            root = k.root(dg, 36)
            bassline(bass, b, 'r-o-r-o-r-o-r-oo' if lv >= 3 else 'r---o---r---o-r-', root, gate=0.8)
            at = k.arp(dg, 60, 4)
            arp(harm, b, at, [0, 1, 2, 3, 2, 1] if lv >= 3 else [0, 2, 1, 2], 16, 0.7, 0.8)
            P(kick, b, 'x-----x-x---x---' if i % 2 else 'x-------x--x----')
            P(sn, b, '----x-------x---')
            P(hat, b, 'o-o-o-o-o-o-o-o-' if lv < 3 else 'o-ooo-ooo-ooo-oo', vel=0.8)
            if i == 3:
                P(sn, b, '----------o-oooo', vel=0.7)
    bass.add(s.E, k.root(0, 36), 1.5)
    kick.add(s.E)
    for i, nn in enumerate(k.arp(0, 60, 7)):
        lead.add(s.E + i * 0.125, nn, 0.12, 0.8)
    lead.add(s.E + 0.875, k.n(7, 4), 1.5, 0.9)
    arp(harm, 0, k.arp(0, 60, 4), [0, 1, 2, 3], 16, 0.7, 0.7, beats=2.0, start=s.E)
    return s


@track
def retro_history_02():
    s = Song('retro_history_02', '舊磁帶 Dusty Tape', 'A minor', 80, 16, 5102, 0.35,
             ['lo-fi', 'tape', 'e-piano', 'boom-bap'], rt=1.6, swing=(0.5, 0.58), riser=(None, 0), tail=5.0)
    k = s.key
    s.bed('hiss', bed_hiss, -44)
    s.bed('crackle', bed_crackle, -38)
    kick = s.stem('kick', d_kick, -12, p=KICK_BAP, lpf=4000., intro=(0.75, 0.7))
    sn = s.stem('snare', d_snare, -15, rev=0.15, p=SN_LOFI, intro=(0.5, 1))
    hat = s.stem('hat', d_hat, -28, pan=0.2, lpf=7000., p=dict(tau=0.022, cut=5000.), intro=(0.25, 1))
    bass = s.stem('bass', i_sub, -16, wow=True, p=dict(h2=0.2), intro=(0.25, 1))
    ep = s.stem('epiano', i_epiano, -17, rev=0.25, wow=True, lpf=3200., chorus=(0.6, 1.5, 0.3), sat=1.3,
                p=dict(bright=0.7), intro=(0.0, 1.2))
    top = s.stem('top', i_epiano, -18, rev=0.3, wow=True, lpf=3000., dly=0.25, dly_beats=0.75, pan=0.2,
                 p=dict(bright=0.9), intro=(0.6, 1))
    A, B = [0, 3, 6, 2], [5, 4, 0, 0]
    form = [(A, 2), (A, 3), (B, 2), (A, 3)]
    rm = np.random.default_rng(35102)
    mA = gen_motif(rm, 2, 2, 0.4, 4, 0, 8)
    MA = join((mA, 0), (vary(rm, mA), 8))
    for ph, (prog, lv) in enumerate(form):
        if lv >= 3:
            mel(top, k, ph * 4, MA, prog, 4, 0.8)
        for i, dg in enumerate(prog):
            b = ph * 4 + i
            t = k.voiced(dg, 55, 4)
            chord(ep, b, t, 2.0, 0.8, gap=0.1, strum=0.03)
            chord(ep, b, t[1:], 1.2, 0.55, gap=0.1, start=2.5, strum=0.03)
            root = k.root(dg, 33)
            bassline(bass, b, 'R==---r=--r=----' if i % 2 == 0 else 'R==-----r=--5=--', root, k.fifth(dg))
            P(kick, b, 'x-----x---x-----' if i % 2 == 0 else 'x--x------x-----')
            P(sn, b, '----x-------x---')
            P(hat, b, 'o-o.o-o.o-o.o-oo' if lv >= 3 else 'o-o-o-o-o-o-o-o-', vel=0.8)
            if i == 3:
                P(sn, b, '--------------.o', vel=0.6)
    kick.add(s.E)
    bass.add(s.E, k.root(0, 33), 3.0)
    chord(ep, 0, k.voiced(0, 55, 4), 6.0, 0.85, gap=0.5, start=s.E, strum=0.06)
    top.add(s.E + 1, k.n(7, 3), 3.0, 0.7)
    return s


@track
def retro_history_03():
    s = Song('retro_history_03', '像素編年史 Pixel Chronicle', 'E minor', 104, 20, 5103, 0.5,
             ['8-bit', 'nes-arp', 'pulse'], rt=0.9, riser=(None, 0), tail=3.5, end=1)
    k = s.key
    kick = s.stem('kick', d_chipkick, -14, intro=(0.5, 0.7))
    sn = s.stem('snare', d_chipnoise, -18, p=dict(rate=5500., tau=0.08), intro=(0.5, 0.7))
    hat = s.stem('hat', d_chipnoise, -26, p=dict(rate=14000., tau=0.02), intro=(0.25, 1))
    bass = s.stem('tri', i_tribass, -15, intro=(0.0, 1))
    ca = s.stem('chordarp', i_pulse, -22, pan=0.25, p=dict(pw=0.5, dec=0.5, sus=0.8, rel=0.01, lpf=3800.), intro=(0.0, 1.2))
    lead = s.stem('lead', i_pulse, -18, pan=-0.15, dly=0.18, dly_beats=0.75, p=dict(pw=0.125, vib=0.007, lpf=4000.), intro=(0.75, 1))
    A, B = [0, 5, 6, 0], [2, 6, 3, 4]
    form = [(A, 2), (A, 3), (B, 3), (A, 3), (B, 2)]
    rm = np.random.default_rng(35103)
    mA = gen_motif(rm, 2, 2, 0.6, 4, 0, 8)
    mB = gen_motif(rm, 2, 2, 0.55, 7, 2, 10)
    MA = join((mA, 0), (vary(rm, mA), 8))
    MB = join((mB, 0), (vary(rm, mB), 8))
    for ph, (prog, lv) in enumerate(form):
        if lv >= 3:
            mel(lead, k, ph * 4, MB if prog is B else MA, prog, 4, 0.85, gate=0.85)
        for i, dg in enumerate(prog):
            b = ph * 4 + i
            root = k.root(dg, 40)
            bassline(bass, b, 'R==-r=--R==-r=5=' if i % 2 == 0 else 'R==-r=--R=r=o=r=', root, k.fifth(dg), gate=0.85)
            # NES-style fast chord arpeggio: one pulse channel cycling the triad at 32nds,
            # gated in a rhythmic pattern
            at = k.voiced(dg, 64, 3)
            gate_pat = 'xxx-xx-xxxx-xx-x' if lv >= 3 else 'xx--xx--xx--xx--'
            for j, c in enumerate(gate_pat):
                if c == 'x':
                    for q in range(2):
                        ca.add(b * 4 + j * 0.25 + q * 0.125, at[(j * 2 + q) % 3], 0.12, 0.8)
            P(kick, b, 'x---------x-----' if i % 2 == 0 else 'x-----x---x-----')
            P(sn, b, '----x-------x---' if lv >= 3 else '--------x-------')
            P(hat, b, 'o-o-o-o-o-o-o-o-', vel=0.8)
            if i == 3:
                P(sn, b, '------------o-oo', vel=0.7)
    bass.add(s.E, k.root(0, 40), 1.5)
    kick.add(s.E)
    at = k.arp(0, 64, 6)
    for j in range(12):
        ca.add(s.E + j * 0.125, at[j % 6], 0.12, 0.8 - 0.03 * j)
    lead.add(s.E, k.n(7, 3), 1.6, 0.9)
    return s


# ---- calm_science --------------------------------------------------------
@track
def calm_science_01():
    s = Song('calm_science_01', '寧靜軌道 Quiet Orbit', 'C major', 84, 16, 6101, 0.3,
             ['e-piano', 'soft-pad', 'plucks'], rt=2.4, riser=(None, 0), tail=6.0)
    k = s.key
    ep = s.stem('epiano', i_epiano, -15, rev=0.3, chorus=(0.5, 1.5, 0.3), p=dict(bright=0.7))
    pad = s.stem('pad', i_warmpad, -22, rev=0.4, chorus=(0.3, 2.5, 0.5), p=dict(cut=800.))
    pl = s.stem('pluck', i_ks, -20, rev=0.35, dly=0.35, dly_beats=1.5, spread=0.5,
                p=dict(t60=1.4, bright=0.4, lpf=2800., damp=False), intro=(0.4, 1))
    bass = s.stem('bass', i_sub, -19, p=dict(att=0.03, rel=0.3), intro=(0.3, 1))
    A, B = [0, 5, 3, 4], [3, 0, 1, 4]
    form = [(A, 1), (A, 2), (B, 2), (A, 2)]
    for ph, (prog, lv) in enumerate(form):
        for i, dg in enumerate(prog):
            b = ph * 4 + i
            t = k.voiced(dg, 55, 4)
            chord(pad, b, t[:3], 4, 0.8, gap=0.5)
            # broken e-piano chord
            pat = [(0, 0), (0.5, 2), (1, 1), (1.5, 3), (2.5, 2), (3, 1)] if i % 2 == 0 else [(0, 0), (0.5, 1), (1.5, 2), (2, 3), (3, 2)]
            for off, ix in pat:
                ep.add(b * 4 + off, t[ix], 1.5, 0.85 if off == 0 else 0.65)
            bass.add(b * 4, k.root(dg, 36), 3.5, 0.9)
            if lv >= 2:
                at = k.arp(dg, 72, 5)
                arp(pl, b, at, [None, 2, None, 4, 3, None, 1, None] if i % 2 == 0 else [None, 0, 2, None, None, 3, None, 1], 8, 1.0, 0.75)
    chord(ep, 0, k.voiced(0, 55, 4), 6.0, 0.85, gap=0.5, start=s.E, strum=0.08)
    end_pad(pad, s, k.voiced(0, 55, 3))
    bass.add(s.E, k.root(0, 36), 5.0)
    pl.add(s.E + 1, k.n(7, 4), 2.0, 0.7)
    pl.add(s.E + 1.5, k.n(9, 4), 2.0, 0.6)
    return s


@track
def calm_science_02():
    s = Song('calm_science_02', '靜水 Still Water', 'D major', 76, 16, 6102, 0.2,
             ['ambient', 'pads', 'bells', 'no-drums'], rt=3.8, riser=(None, 0), tail=8.0)
    k = s.key
    pad = s.stem('pad', i_superpad, -19, rev=0.45, chorus=(0.25, 3.0, 0.4), p=dict(cut=1000., att=1.2, rel=1.6, det=0.008))
    lo = s.stem('low', i_sinepad, -22, rev=0.3, p=dict(att=1.0, rel=1.5))
    bell = s.stem('bell', i_bell, -21, rev=0.5, dly=0.4, dly_beats=1.5, dly_fb=0.5, spread=0.5,
                  p=dict(ratio=2.0, idx=0.9, t60=2.6), intro=(0.5, 1))
    A, B = [0, 3, 0, 4], [5, 3, 0, 4]
    form = [A, B, A, B]
    rm = np.random.default_rng(36102)
    for ph, prog in enumerate(form):
        m = gen_motif(rm, 4, 1, 0.4, 4, 0, 8, leap=0.1, rest=2.0)
        mel(bell, k, ph * 4, m, prog, 4, 0.8)
        for i, dg in enumerate(prog):
            b = ph * 4 + i
            t = k.voiced(dg, 57, 3)
            chord(pad, b, t + [k.n(dg + 8, 3)], 4, 0.8, gap=0.2)
            lo.add(b * 4, k.root(dg, 38), 3.8, 0.9)
            lo.add(b * 4, k.root(dg, 38) + k.fifth(dg), 3.8, 0.5)
    t = k.voiced(0, 57, 3)
    end_pad(pad, s, t + [k.n(8, 3)])
    lo.add(s.E, k.root(0, 38), 6.0)
    bell.add(s.E, k.n(4, 4), 3.0, 0.8)
    bell.add(s.E + 1, k.n(7, 4), 3.0, 0.7)
    return s


@track
def calm_science_03():
    s = Song('calm_science_03', '微小規律 Small Patterns', 'A minor', 92, 20, 6103, 0.35,
             ['minimal', 'marimba', 'soft-kick'], rt=1.8, riser=(None, 0), tail=5.0)
    k = s.key
    kick = s.stem('kick', d_kick, -16, p=KICK_SOFT, intro=(0.75, 0.7))
    m1 = s.stem('marimbaL', i_tine, -16, pan=-0.4, rev=0.25, p=MARIMBA)
    m2 = s.stem('marimbaR', i_tine, -18, pan=0.4, rev=0.25, dly=0.15, dly_beats=0.75, p=MARIMBA, intro=(0.4, 1))
    bass = s.stem('bass', i_sub, -18, p=dict(att=0.02, rel=0.2), intro=(0.3, 1))
    pad = s.stem('pad', i_warmpad, -24, rev=0.4, p=dict(cut=700.))
    prog = [0, 0, 5, 5, 2, 2, 6, 6, 0, 0, 5, 5, 3, 3, 4, 4, 0, 0, 5, 6]
    lvl = [1, 2, 2, 3, 2]
    p1 = [0, 2, 1, 3, 2, 1, 0, 2]            # 8-step cell
    p2 = [3, None, 2, 4, None, 3, 1, None, 2, 4, None, 3]   # 12-step cell (phases against p1)
    for b in range(20):
        dg, lv = prog[b], lvl[b // 4]
        t1 = k.arp(dg, 57, 5)
        t2 = k.arp(dg, 64, 6)
        arp(m1, b, t1, p1, 8, 0.9, 0.8, [1, .6, .75, .6])
        if lv >= 2:
            for j in range(16):
                o = p2[(b * 16 + j) % 12]
                if o is not None and (lv >= 3 or j % 2 == 0):
                    m2.add(b * 4 + j * 0.25, t2[o], 0.3, 0.7 if j % 4 else 0.85)
        P(kick, b, 'x-------o-------' if lv < 3 else 'x-------x-----o-')
        if b % 2 == 0:
            bass.add(b * 4, k.root(dg, 33), 7.0, 0.9)
            chord(pad, b, k.voiced(dg, 57, 3), 8, 0.8)
    kick.add(s.E)
    bass.add(s.E, k.root(0, 33), 4.0)
    end_pad(pad, s, k.voiced(0, 57, 3))
    for i, nn in enumerate(k.arp(0, 57, 5)):
        m1.add(s.E + i * 0.5, nn, 0.5, 0.85 - 0.08 * i)
    m2.add(s.E, k.n(7, 3), 0.5, 0.8)
    return s


# ---- build_up ------------------------------------------------------------
def _impact(s, k, boom, crash, pad, tones, sub=None):
    boom.add(s.E, vel=1.0)
    crash.add(s.E, vel=1.0)
    end_pad(pad, s, tones, vel=0.9)
    if sub is not None:
        sub.add(s.E, k.root(0, 28 if k.pc >= 4 else 36) , 5.0, 1.0)


@track
def build_up_01():
    s = Song('build_up_01', '點火 Ignition', 'E minor', 124, 20, 7101, 0.7,
             ['build', 'riser', 'snare-roll', 'edm'], hold=4, rt=2.2, ratio=1.4, tail=7.0, riser=('soft', -24.0))
    k = s.key
    R0, R1 = 16, 80           # rise region in beats
    kick = s.stem('kick', d_kick, -11, intro=(1.0, 1), auto_gain=ramp(R0, 48, -5.0, 0.0, False))
    hat = s.stem('hat', d_hat, -25, pan=0.25, intro=(1.0, 1))
    sn = s.stem('snare', d_snare, -15, rev=0.2, p=SN_TIGHT, intro=(1.0, 1))
    bass = s.stem('bass', i_sawbass, -17, duck=0.4, p=dict(cut=900., env=0.1, sus=0.4),
                  auto_lp=ramp(R0, R1, 420., 5000.), auto_gain=ramp(R0, R1, -1.5, 0.0, False), intro=(0.0, 1.5))
    pad = s.stem('pad', i_superpad, -20, rev=0.35, duck=0.3, p=dict(cut=6000.),
                 auto_lp=ramp(R0, R1, 650., 7000.), auto_gain=ramp(R0, R1, -2.0, 2.0, False))
    ar = s.stem('arp', i_pluck, -18, dly=0.35, dly_beats=0.75, rev=0.2, spread=0.5, p=dict(cut=3000.),
                auto_lp=ramp(32, R1, 600., 6500.), auto_gain=ramp(32, R1, -8.0, 1.0, False))
    lead = s.stem('lead', i_softlead, -17, rev=0.3, dly=0.3, dly_beats=1.5, auto_gain=ramp(48, R1, -4.0, 2.0, False))
    rise = s.stem('riser', i_riser, -15, rev=0.2)
    boom = s.stem('boom', d_boom, -9, rev=0.4)
    crash = s.stem('crash', d_crash, -17, rev=0.5, p=dict(tau=1.4))
    sub = s.stem('subhit', i_sub, -11, p=dict(rel=1.5))
    s.duck_beats = list(range(R0, s.E))
    prog = [0, 5, 2, 6]
    for b in range(20):
        dg = prog[b % 4]
        ph = b // 4            # 0 = hold, 1..4 rise
        t = k.voiced(dg, 59, 3)
        chord(pad, b, t + ([t[0] + 12] if ph >= 2 else []), 4, 0.8)
        root = k.root(dg, 28)
        bassline(bass, b, 'r-r-r-r-r-r-r-r-' if ph < 3 else 'r-rrr-rrr-rrr-rr', root)
        if ph >= 1:
            P(kick, b, 'x---x---x---x---')
            P(hat, b, '--o---o---o---o-' if ph < 3 else 'o.x.o.x.o.x.o.x.', vel=0.6 + 0.1 * ph)
        if ph >= 2:
            arp(ar, b, k.arp(dg, 64, 4), [0, 2, 1, 3, 2, 1, 3, 2], 16, 0.8, 0.8)
        if ph == 3:
            P(sn, b, '----x-------x---', vel=0.6)
            lead.add(b * 4, k.n(k.snap(4, dg), 4), 3.5, 0.7)
        if ph == 4:
            lead.add(b * 4, k.n(k.snap(7 + (b - 16), dg), 4), 3.5, 0.85)
    roll(sn, 64, 80, 0.3, 1.0)
    rise.add(64, k.n(0, 3), 16, 1.0, tone=0.5)
    t = k.voiced(0, 59, 3)
    _impact(s, k, boom, crash, pad, t + [t[0] + 12], sub)
    kick.add(s.E)
    lead.add(s.E, k.n(7, 4), 4.0, 0.9)
    return s


@track
def build_up_02():
    s = Song('build_up_02', '破曉攀升 Dawn Ascent', 'C minor', 100, 16, 7102, 0.75,
             ['build', 'cinematic', 'crescendo'], hold=4, rt=3.2, ratio=1.4, tail=8.0, riser=('soft', -25.0))
    k = s.key
    R0, R1 = 16, 64
    lows = s.stem('lowstr', i_strings, -15, rev=0.35, p=dict(att=0.3, dec=0.8, sus=0.85, rel=0.5, cut=1100.),
                  auto_gain=ramp(R0, R1, -8.0, 1.0, False))
    pn = s.stem('piano', i_piano, -15, rev=0.35, p=dict(bright=0.4), auto_gain=ramp(R0, R1, -5.0, -1.0, False))
    tk = s.stem('taiko', d_taiko, -12, rev=0.3, auto_gain=ramp(R0, R1, -12.0, 1.0, False), intro=(0.5, 1))
    osti = s.stem('ostinato', i_strings, -16, rev=0.3, spread=0.3, p=dict(dec=0.15, cut=3200.),
                  auto_lp=ramp(R0, R1, 700., 6000.), auto_gain=ramp(R0, R1, -12.0, 2.0, False), intro=(1.0, 1))
    br = s.stem('brass', i_brass, -15, rev=0.4, p=dict(att=0.8, cut=1600.), auto_gain=ramp(32, R1, -7.0, 3.0, False), intro=(1.0, 1))
    ch = s.stem('choir', i_choir, -20, rev=0.45, p=dict(vowel='a', att=0.6), auto_gain=ramp(40, R1, -6.0, 3.0, False), intro=(1.0, 1))
    sn = s.stem('snare', d_snare, -15, rev=0.3, p=dict(tn=0.07), intro=(1.0, 1))
    rise = s.stem('riser', i_riser, -15, rev=0.25, intro=(1.0, 1))
    boom = s.stem('boom', d_boom, -9, rev=0.4, p=dict(ta=1.6))
    crash = s.stem('crash', d_crash, -17, rev=0.5, p=dict(tau=1.6))
    prog = [0, 5, 3, 6, 0, 5, 3, 6, 0, 5, 2, 6, 3, 5, 6, 6]
    op = [0, 4, 2, 4, 0, 4, 2, 4]
    op16 = [0, 2, 4, 2, 0, 2, 4, 7, 0, 2, 4, 2, 7, 4, 2, 4]
    for b in range(16):
        dg = prog[b]
        ph = b // 4
        lows.add(b * 4, k.root(dg, 36), 3.7, 0.9)
        lows.add(b * 4, k.root(dg, 36) + 12, 3.7, 0.6)
        t = k.arp(dg, 55, 4)
        for off, ix in ((0, 0), (1, 2), (1.5, 1), (2.5, 3), (3, 2)):
            pn.add(b * 4 + off, t[ix], 1.2, 0.8 if off == 0 else 0.6)
        P(tk, b, 'x-------o-------' if ph == 0 else 'x-----o-x-----o-' if ph == 1 else 'x--o--o-x--o--o-' if ph == 2 else 'x-oox-oox-ooxooo')
        if ph >= 1:
            if ph == 1:
                for j, d in enumerate(op):
                    osti.add(b * 4 + j * 0.5, k.n(dg + d, 3), 0.3, 0.8)
            else:
                for j, d in enumerate(op16):
                    osti.add(b * 4 + j * 0.25, k.n(dg + d, 3), 0.2, 1.0 if j % 4 == 0 else 0.7)
        if ph >= 2:
            br.add(b * 4, k.n(k.snap(4 if b < 12 else 7, dg), 3), 3.8, 0.85)
            br.add(b * 4, k.root(dg, 43), 3.8, 0.7)
        if ph >= 2 and b >= 10:
            chord(ch, b, k.voiced(dg, 60, 3), 4, 0.8)
    roll(sn, 48, 64, 0.25, 1.0, plan=((1.0, 0.25), (0.5, 0.5), (0.25, 0.85), (0.125, 1.0)))
    rise.add(48, k.n(0, 3), 16, 1.0, tone=0.4, f1=5000.)
    _impact(s, k, boom, crash, ch, k.voiced(0, 60, 3))
    tk.add(s.E)
    for nn in k.voiced(0, 48, 3):
        br.add(s.E, nn, 6.0, 0.85)
    lows.add(s.E, k.root(0, 36), 7.0, 0.9)
    return s


@track
def build_up_03():
    s = Song('build_up_03', '全速推進 Overdrive', 'A minor', 138, 24, 7103, 0.8,
             ['build', 'fast', 'synth', 'snare-roll'], hold=8, rt=2.0, ratio=1.4, tail=7.0, riser=('soft', -24.0), intro=2)
    k = s.key
    R0, R1 = 32, 96
    hat = s.stem('hat', d_hat, -27, pan=0.2, intro=(0.3, 1), auto_gain=ramp(R0, R1, -3.0, 2.0, False))
    kick = s.stem('kick', d_kick, -11, p=dict(f0=160., f1=50., ta=0.16), intro=(1.0, 1), auto_gain=ramp(R0, 64, -6.0, 0.0, False))
    sn = s.stem('snare', d_snare, -15, rev=0.2, p=SN_TIGHT, intro=(1.0, 1))
    sub = s.stem('sub', i_sub, -17, duck=0.5, auto_gain=ramp(R0, R1, -2.0, 0.0, False))
    ar = s.stem('arp', i_pluck, -16, dly=0.35, dly_beats=0.75, rev=0.2, spread=0.5, p=dict(cut=4000., env=0.09),
                auto_lp=ramp(R0, R1, 520., 6500.), auto_gain=ramp(R0, R1, -3.0, 1.0, False))
    stab = s.stem('stab', i_superpad, -20, rev=0.3, duck=0.5, p=dict(cut=6000., att=0.01, rel=0.25),
                  auto_lp=ramp(R0, R1, 500., 7500.), auto_gain=ramp(R0, R1, -9.0, 2.0, False), intro=(1.0, 1))
    b16 = s.stem('bass16', i_sawbass, -20, duck=0.5, p=dict(cut=1400., env=0.06, sus=0.3, sub=0.0),
                 auto_lp=ramp(48, R1, 400., 4500.), auto_gain=ramp(48, R1, -8.0, 1.0, False), intro=(1.0, 1))
    rise = s.stem('riser', i_riser, -14, rev=0.2, intro=(1.0, 1))
    boom = s.stem('boom', d_boom, -9, rev=0.4)
    crash = s.stem('crash', d_crash, -17, rev=0.5, p=dict(tau=1.4))
    s.duck_beats = list(range(R0, s.E))
    prog = [0, 0, 5, 5, 0, 0, 6, 6, 0, 0, 5, 5, 3, 3, 6, 6, 0, 5, 3, 6, 0, 5, 6, 6]
    order = [0, 2, 1, 3, 0, 2, 1, 4]
    for b in range(24):
        dg = prog[b]
        ph = b // 4      # 0,1 hold ; 2..5 rise
        arp(ar, b, k.arp(dg, 57, 5), order if b % 2 == 0 else order[::-1], 16, 0.8, 0.8, [1, .6, .8, .6])
        sub.add(b * 4, k.root(dg, 33), 3.7, 0.9)
        P(hat, b, '--o---o---o---o-' if ph < 4 else 'o.x.o.x.o.x.o.x.')
        if ph >= 2:
            P(kick, b, 'x---x---x---x---')
            t = k.voiced(dg, 57, 3)
            pat = 'x-----x---x-----' if ph < 4 else 'x--x--x-x--x--x-'
            for j, c in enumerate(pat):
                if c == 'x':
                    for nn in t + [t[0] + 12]:
                        stab.add(b * 4 + j * 0.25, nn, 0.4, 0.85)
        if ph >= 3:
            bassline(b16, b, 'rrrrrrrrrrrrrrro', k.root(dg, 33) + 12)
        if ph == 3:
            P(sn, b, '----x-------x---', vel=0.55)
    roll(sn, 64, 96, 0.3, 1.0, plan=((1.0, 0.25), (0.5, 0.5), (0.25, 0.875), (0.125, 1.0)))
    rise.add(64, k.n(0, 3), 32, 1.0, tone=0.5)
    t = k.voiced(0, 57, 3)
    _impact(s, k, boom, crash, stab, t + [t[0] + 12])
    for nn in t:
        stab.add(s.E, nn + 12, 6.0, 0.6, att=0.01, rel=2.5)
    kick.add(s.E)
    sub.add(s.E, k.root(0, 33), 5.0)
    return s


# ---- outro_summary -------------------------------------------------------
@track
def outro_summary_01():
    s = Song('outro_summary_01', '結語 Closing Thoughts', 'C major', 92, 16, 8101, 0.35,
             ['warm', 'piano', 'resolved'], rt=2.6, riser=(None, 0), tail=7.0)
    k = s.key
    pad = s.stem('pad', i_warmpad, -19, rev=0.4, chorus=(0.3, 2.5, 0.5), p=dict(cut=950.))
    pn = s.stem('piano', i_piano, -13, rev=0.35, p=dict(bright=0.45), intro=(0.4, 1))
    pl = s.stem('pianoL', i_piano, -16, rev=0.3, pan=-0.15, p=dict(bright=0.35), intro=(0.0, 1.2))
    bass = s.stem('bass', i_sub, -19, p=dict(att=0.03, rel=0.3))
    shk = s.stem('shaker', d_shaker, -30, pan=0.3, intro=(0.3, 1))
    A, B = [0, 4, 5, 3], [3, 4, 0, 0]
    form = [(A, 1), (A, 2), (B, 2), (A, 2)]
    rm = np.random.default_rng(38101)
    mA = gen_motif(rm, 2, 2, 0.5, 4, 0, 9)
    mB = gen_motif(rm, 2, 2, 0.45, 7, 2, 10)
    MA = join((mA, 0), (vary(rm, mA), 8))
    MB = join((mB, 0), (vary(rm, mB), 8))
    for ph, (prog, lv) in enumerate(form):
        mel(pn, k, ph * 4, MB if prog is B else MA, prog, 4, 0.85)
        for i, dg in enumerate(prog):
            b = ph * 4 + i
            t = k.voiced(dg, 52, 3)
            chord(pad, b, t, 4, 0.8, gap=0.4)
            lh = k.arp(dg, 43, 4)
            for off, ix in ((0, 0), (1, 2), (2, 1), (3, 3)) if lv < 2 else ((0, 0), (0.5, 1), (1, 2), (2, 1), (2.5, 2), (3, 3)):
                pl.add(b * 4 + off, lh[ix], 1.5, 0.8 if off == 0 else 0.6)
            bass.add(b * 4, k.root(dg, 36), 3.5, 0.9)
            if lv >= 2:
                P(shk, b, '--o---o---o---o-')
    end_pad(pad, s, k.voiced(0, 52, 3))
    bass.add(s.E, k.root(0, 36), 5.0)
    for j, nn in enumerate([k.n(0, 2), k.n(4, 2), k.n(0, 3), k.n(2, 3), k.n(4, 3), k.n(7, 3)]):
        (pl if j < 3 else pn).add(s.E + j * 0.12, nn, 6.0, 0.85)
    pn.add(s.E + 2, k.n(9, 3), 4.0, 0.6)
    return s


@track
def outro_summary_02():
    s = Song('outro_summary_02', '下次見 See You Next Time', 'G major', 104, 20, 8102, 0.5,
             ['hopeful', 'light-beat', 'guitar-pluck'], rt=1.8, riser=('rev', -24.0), tail=5.5)
    k = s.key
    kick = s.stem('kick', d_kick, -13, p=dict(f0=120., f1=50., ta=0.15, click=0.1), intro=(0.75, 0.7))
    sn = s.stem('snare', d_snare, -18, rev=0.25, p=SN_LOFI, intro=(0.5, 1))
    hat = s.stem('hat', d_hat, -27, pan=0.25, intro=(0.3, 1))
    bass = s.stem('bass', i_sub, -17, p=dict(h2=0.25, rel=0.08), intro=(0.25, 1))
    gt = s.stem('guitar', i_ks, -17, rev=0.25, dly=0.3, dly_beats=0.75, spread=0.45,
                p=dict(t60=1.6, bright=0.5, lpf=3500., damp=False))
    ep = s.stem('epiano', i_epiano, -19, rev=0.3, chorus=(0.5, 1.5, 0.3), p=dict(bright=0.6))
    ld = s.stem('lead', i_softlead, -19, rev=0.35, dly=0.25, dly_beats=1.5, p=dict(cut=1900.), intro=(0.6, 1))
    A, B = [3, 0, 4, 5], [3, 4, 0, 0]
    form = [(A, 2), (A, 3), (B, 2), (A, 3), (B, 3)]
    rm = np.random.default_rng(38102)
    mA = gen_motif(rm, 2, 2, 0.45, 2, 0, 8)
    mB = gen_motif(rm, 2, 2, 0.4, 4, 0, 9)
    MA = join((mA, 0), (vary(rm, mA), 8))
    MB = join((mB, 0), (vary(rm, mB), 8))
    for ph, (prog, lv) in enumerate(form):
        if lv >= 3:
            mel(ld, k, ph * 4, MB if prog is B else MA, prog, 4, 0.8)
        for i, dg in enumerate(prog):
            b = ph * 4 + i
            chord(ep, b, k.voiced(dg, 55, 3), 3.5, 0.75, strum=0.02)
            arp(gt, b, k.arp(dg, 55, 6), [0, 2, 3, 4, 2, 3, 5, 3] if i % 2 == 0 else [0, 2, 4, 3, 2, 4, 3, 2], 8, 1.0, 0.75, [1, .65, .8, .65])
            root = k.root(dg, 36)
            bassline(bass, b, 'R==---r=R==--r5=' if i % 2 == 0 else 'R==---r=R=====--', root, k.fifth(dg) - 12 if root > 41 else k.fifth(dg))
            P(kick, b, 'x-----x---x-----' if i % 2 == 0 else 'x-------x-x-----')
            P(sn, b, '----x-------x---', vel=0.8)
            P(hat, b, 'o-o-o-o-o-o-o-o-' if lv < 3 else 'o-o.o-o.o-o.o-oo', vel=0.8)
            if i == 3:
                P(sn, b, '--------------oo', vel=0.5)
    kick.add(s.E)
    bass.add(s.E, k.root(0, 36), 3.5)
    chord(ep, 0, k.voiced(0, 55, 3), 6.0, 0.85, gap=0.5, start=s.E, strum=0.03)
    for i, nn in enumerate(k.arp(0, 55, 6)):
        gt.add(s.E + i * 0.25, nn, 2.0, 0.85 - 0.05 * i)
    ld.add(s.E, k.n(7, 3), 3.0, 0.7)
    return s


@track
def outro_summary_03():
    s = Song('outro_summary_03', '音樂盒回憶 Music Box Memory', 'F major', 80, 16, 8103, 0.3,
             ['music-box', 'bells', 'nostalgic'], rt=2.8, riser=(None, 0), tail=7.0)
    k = s.key
    mb = s.stem('musicbox', i_tine, -15, rev=0.35, dly=0.15, dly_beats=1.5, spread=0.25, p=MBOX)
    mb2 = s.stem('musicbox_lo', i_tine, -18, rev=0.3, pan=-0.2, p=dict(MBOX, t60=1.3), intro=(0.0, 1.2))
    bell = s.stem('bell', i_bell, -24, rev=0.5, pan=0.3, p=dict(ratio=2.0, idx=0.8, t60=2.5), intro=(0.5, 1))
    pad = s.stem('pad', i_warmpad, -22, rev=0.45, chorus=(0.3, 2.5, 0.5), p=dict(cut=750.))
    bass = s.stem('bass', i_sub, -20, p=dict(att=0.04, rel=0.4))
    A, B = [0, 5, 3, 4], [3, 4, 2, 5]
    B2 = [3, 4, 0, 4]
    form = [A, A, B, A]
    rm = np.random.default_rng(38103)
    mA = gen_motif(rm, 2, 2, 0.6, 7, 2, 11)
    mB = gen_motif(rm, 2, 2, 0.5, 9, 4, 12)
    MA = join((mA, 0), (vary(rm, mA), 8))
    MA2 = join((mA, 0), (vary(rm, mA), 8))
    MB = join((mB, 0), (vary(rm, mB), 8))
    for ph, prog in enumerate(form):
        mel(mb, k, ph * 4, MB if prog is B else (MA if ph == 0 else MA2), prog, 4, 0.85)
        for i, dg in enumerate(prog):
            b = ph * 4 + i
            lh = k.arp(dg, 60, 4)
            arp(mb2, b, lh, [0, 2, 1, 2, 3, 2, 1, 2] if ph else [0, None, 1, None, 2, None, 1, None], 8, 1.0, 0.65)
            chord(pad, b, k.voiced(dg, 53, 3), 4, 0.8, gap=0.4)
            bass.add(b * 4, k.root(dg, 41), 3.5, 0.9)
            if i % 2 == 0 and ph >= 1:
                bell.add(b * 4 + 2, k.n(k.snap(11, dg), 4), 2.0, 0.6)
    end_pad(pad, s, k.voiced(0, 53, 3))
    bass.add(s.E, k.root(0, 41), 5.0)
    for i, nn in enumerate(k.arp(0, 65, 7)):
        mb.add(s.E + i * (0.25 + 0.03 * i), nn, 2.0, 0.85 - 0.04 * i)   # slowing arpeggio
    bell.add(s.E, k.n(7, 4), 3.0, 0.7)
    return s


ORDER = [m + '_0%d' % i for m in ('tech_electronic', 'cinematic_epic', 'suspense', 'light_humor',
                                  'retro_history', 'calm_science', 'build_up', 'outro_summary')
         for i in (1, 2, 3)]


# ==========================================================================
# CLI
# ==========================================================================
def _job(a):
    tid, stats = a
    try:
        return build_track(tid, stats)
    except Exception:
        import traceback
        return tid, traceback.format_exc()


def main():
    try:
        sys.stdout.reconfigure(encoding='utf-8')
    except Exception:
        pass
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--only', default='')
    ap.add_argument('--jobs', type=int, default=min(12, os.cpu_count() or 4))
    ap.add_argument('--list', action='store_true')
    ap.add_argument('--stats', action='store_true', help='print per-stem levels')
    ap.add_argument('--spectro', action='store_true', help='also render spectrogram PNGs to out/audiogen/png')
    a = ap.parse_args()
    if a.list:
        for tid in ORDER:
            s = TRACKS[tid]()
            print('%-20s %3d bpm  %-11s %2d bars  seed %d  %s' % (tid, s.bpm, s.key.name, s.bars, s.seed, s.title))
        return 0
    ids = [x for x in a.only.split(',') if x] or ORDER
    bad = [x for x in ids if x not in TRACKS]
    if bad:
        print('unknown id(s):', bad)
        return 2
    os.makedirs(TMP_DIR, exist_ok=True)
    os.makedirs(os.path.dirname(PART), exist_ok=True)
    t0 = time.time()
    jobs = [(i, a.stats) for i in ids]
    if a.jobs > 1 and len(ids) > 1:
        import multiprocessing as mp
        with mp.Pool(min(a.jobs, len(ids))) as pool:
            res = list(pool.imap_unordered(_job, jobs))
    else:
        res = [_job(j) for j in jobs]
    items, reps, fails = {}, {}, []
    for x, y in res:
        if isinstance(x, str):
            fails.append(x)
            print('FAILED', x, '\n', y)
            continue
        items[x['id']] = x
        reps[x['id']] = y
    # merge into existing part / report
    old, oldr = {}, {}
    if os.path.exists(PART):
        with open(PART, encoding='utf-8') as fh:
            old = {i['id']: i for i in json.load(fh).get('items', [])}
    rp = os.path.join(TMP_DIR, 'music_report.json')
    if os.path.exists(rp):
        with open(rp, encoding='utf-8') as fh:
            oldr = json.load(fh)
    old.update(items)
    oldr.update(reps)
    with open(PART, 'w', encoding='utf-8', newline='\n') as fh:
        json.dump({'items': [old[i] for i in ORDER if i in old]}, fh, ensure_ascii=False, indent=1)
        fh.write('\n')
    with open(rp, 'w', encoding='utf-8', newline='\n') as fh:
        json.dump(oldr, fh, ensure_ascii=False, indent=1)
    for tid in ids:
        if tid not in reps:
            continue
        r = reps[tid]
        sm = ' '.join('%s=%s' % (k, 'ok' if v['ok'] else 'BAD') for k, v in r['seams'].items())
        print('%-20s %5.1fs  LUFS %.1f  TP %.1f  off %s  %s  cen %.0f Hz  1-4k %.1f%%  %.0f kB' % (
            tid, r['render_s'], r['lufs'], r['truePeak'], list(r['offsets'].values()), sm,
            r['stats']['centroid'], 100 * r['stats']['share_1k_4k'], sum(r['sizes'].values()) / 1024))
    if a.spectro:
        for tid in ids:
            if tid in reps:
                spectro(tid)
    print('done: %d ok, %d failed, %.1f s' % (len(items), len(fails), time.time() - t0))
    return 1 if fails else 0


if __name__ == '__main__':
    sys.exit(main())
