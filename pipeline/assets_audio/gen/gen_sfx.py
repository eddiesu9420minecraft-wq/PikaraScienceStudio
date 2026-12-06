#!/usr/bin/env python
"""gen_sfx.py - procedural SFX + ambience library generator (Pikara Science Studio v0.4.0).

100 % original audio: every sound is synthesised here from seeded numpy Generators
(no samples, no downloads).  Deterministic: same code -> same files.

  python gen_sfx.py                 render everything + write parts/sfx.json
  python gen_sfx.py --only id,id    re-render some ids (manifest entries are merged)
  python gen_sfx.py --list          list ids
  python gen_sfx.py --verify        re-measure every shipped file from disk (independent checks)
  python gen_sfx.py --png           spectrogram / waveform contact sheets -> out/audiogen_sfx/png

Output: public/assets/library/sfx/*.flac (48 kHz stereo 16-bit),
        public/assets/library/ambience/*.m4a (AAC 192k, [pad][loop][pad], pad = 24000 samples),
        assets_audio/gen/parts/sfx.json
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import sfx_core as C  # noqa: E402
from sfx_core import (N, SR, TAU, Buf, add_circ, band_shape, bell, bp, circ_eq, circ_noise, circ_reverb,  # noqa: E402
                      click, echo, env_asr, env_gauss, env_perc, env_seg, fade_in, fade_out, glide, harm, hp, lin,
                      lp, modal, noise, osc, pan, reverb, saw, softclip, st, svf, tt, voice, widen)

ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
LIB = os.path.join(ROOT, "public", "assets", "library")
TMP = os.path.join(ROOT, "out", "audiogen_sfx")
PART = os.path.join(HERE, "parts", "sfx.json")
SCRIPT_REL = "assets_audio/gen/gen_sfx.py"
PAD = 24000
AUTHOR = "Pikara Science Studio (procedurally synthesised by gen_sfx.py)"

REG: dict[str, dict] = {}
AMB: dict[str, dict] = {}


def sfx(id, title, tags, seed, loop=False, fade=0.03, fin=0.0005):
    def deco(fn):
        REG[id] = dict(id=id, title=title, tags=tags, seed=seed, loop=loop, fade=fade, fin=fin, fn=fn,
                       category=id.split("_")[0])
        return fn
    return deco


def amb(id, title, tags, seed, seconds):
    def deco(fn):
        AMB[id] = dict(id=id, title=title, tags=tags, seed=seed, seconds=seconds, fn=fn)
        return fn
    return deco


# ----------------------------------------------------------------------------
# shared voices
# ----------------------------------------------------------------------------
def mix(*layers):
    """layers: array | (array, at_sec) | (array, at_sec, gain) -> stereo array"""
    b = Buf()
    for L in layers:
        if isinstance(L, tuple):
            x, at, g = (tuple(L) + (0.0, 1.0)[len(L) - 1:])[:3]
        else:
            x, at, g = L, 0.0, 1.0
        b.add(x, at, g)
    return b.a


def blip(f, dur, tau, attack=0.0012, h2=0.15, shape="sin"):
    n = N(dur)
    return (osc(f, n, shape) + h2 * osc(np.asarray(f) * 2 if not np.isscalar(f) else 2 * f, n)) * env_perc(n, attack, tau)


def fm_blip(f, dur, tau, idx=1.5, ratio=2.0, idx_tau=0.01, attack=0.001):
    n = N(dur)
    t = tt(n)
    return np.sin(TAU * f * t + idx * np.exp(-t / idx_tau) * np.sin(TAU * f * ratio * t)) * env_perc(n, attack, tau)


def thump(f0, f1, tau, dur=None, attack=0.0006):
    n = N(dur or tau * 7)
    return osc(glide(f0, f1, n, "fast")) * env_perc(n, attack, tau)


def dtick(rng, f, tau=0.006, noise_amt=0.5):
    """short pitched data tick with a noise transient"""
    n = N(tau * 8 + 0.004)
    t = tt(n)
    y = np.sin(TAU * f * t) * np.exp(-t / tau) + 0.4 * np.sin(TAU * f * 1.5 * t) * np.exp(-t / (tau * 0.5))
    c = click(rng, 2200, 6500, 0.0005, 0.004) * noise_amt
    y[: len(c)] += c
    return y


def grain(f, dur, phase=0.0):
    n = N(dur)
    return np.sin(TAU * f * tt(n) + phase) * np.hanning(n)


def bal(x, p):
    """balance a stereo signal, p in [-1,1] scalar/array"""
    th = (np.asarray(p) + 1.0) * np.pi / 4.0
    y = np.array(x, copy=True)
    y[:, 0] *= np.cos(th) * np.sqrt(2)
    y[:, 1] *= np.sin(th) * np.sqrt(2)
    return y


def agauss(n, pk, wr, wf):
    t = tt(n)
    w = np.where(t < pk, wr, wf)
    return np.exp(-0.5 * ((t - pk) / w) ** 2)


def whoosh(rng, dur, pk, wr, wf, f_pts, q, p0, p1, color="pink", width=0.45):
    n = N(dur)
    fc = env_seg(f_pts, n)
    y = svf(svf(noise(rng, n, color), fc, q, "bp"), fc, q, "bp")  # 2 passes: 12 dB/oct skirts
    y *= agauss(n, pk, wr, wf) * env_asr(n, 0.01, 0.03)
    x = widen(y, rng, width, 18.0)
    return bal(x, np.linspace(p0, p1, n))


PENT = [988, 1175, 1319, 1568, 1760, 1976]


# ----------------------------------------------------------------------------
# signal
# ----------------------------------------------------------------------------
@sfx("signal_blip_01", "訊號單嗶（亮）", ["signal", "blip", "single"], 1101)
def _(rng):
    n = N(0.09)
    m = blip(glide(1480, 1320, n, "fast"), 0.09, 0.022, 0.0008, 0.15)
    m[: N(0.01)] += click(rng, 1500, 6000, 0.0008, 0.01) * 0.35
    return reverb(widen(m, rng, 0.25), rng, 0.35, 0.18), 0.0, "onset"


@sfx("signal_blip_02", "訊號單嗶（圓潤）", ["signal", "blip", "single", "soft"], 1102)
def _(rng):
    m = fm_blip(740, 0.16, 0.045, 1.8, 2.0, 0.012, 0.001) + 0.3 * blip(370, 0.16, 0.05, 0.001, 0.0, "tri")
    m[: N(0.008)] += click(rng, 900, 4000, 0.0008, 0.008) * 0.3
    return echo(reverb(widen(m, rng, 0.2), rng, 0.3, 0.15), 0.11, 0.3, 0.16, 2), 0.0, "onset"


@sfx("signal_double_01", "訊號雙嗶", ["signal", "blip", "double"], 1103)
def _(rng):
    a = blip(988, 0.07, 0.018, 0.0008, 0.2) + 0.25 * osc(988, N(0.07), "tri") * env_perc(N(0.07), 0.0008, 0.012)
    b = blip(1319, 0.09, 0.022, 0.0008, 0.2)
    a[: N(0.006)] += click(rng, 1500, 6000, 0.0006, 0.006) * 0.3
    m = mix((pan(a, -0.15), 0.0), (pan(b, 0.15), 0.095, 0.9))
    return reverb(m, rng, 0.3, 0.16), 0.0, "onset"


@sfx("signal_chirp_up_01", "上升啁啾", ["signal", "chirp", "rising"], 1104)
def _(rng):
    n = N(0.2)
    f = glide(520, 1900, n, "late")
    m = (osc(f) + 0.25 * lp(osc(f, shape="sq"), 3000)) * env_asr(n, 0.0015, 0.045)
    m *= 1.0 - 0.18 * (0.5 + 0.5 * np.sin(TAU * 38 * tt(n)))
    m *= np.linspace(1.0, 0.75, n)
    return echo(reverb(widen(m, rng, 0.3), rng, 0.3, 0.15), 0.09, 0.35, 0.2, 3), 0.0, "onset"


@sfx("signal_chirp_down_01", "下降啁啾", ["signal", "chirp", "falling"], 1105)
def _(rng):
    n = N(0.17)
    t = tt(n)
    f = glide(1750, 440, n, "fast")
    ph = C.phase_of(f)
    m = np.sin(ph + 1.2 * np.exp(-t / 0.03) * np.sin(2 * ph)) * env_perc(n, 0.0008, 0.05) * env_asr(n, 0, 0.03)
    m[: N(0.006)] += click(rng, 1500, 6000, 0.0006, 0.006) * 0.3
    return reverb(widen(m, rng, 0.3), rng, 0.4, 0.2), 0.0, "onset"


@sfx("signal_ping_01", "柔和聲納 ping", ["signal", "ping", "soft", "sonar"], 1106)
def _(rng):
    n = N(0.7)
    m = osc(1568, n) * env_perc(n, 0.002, 0.2) + 0.25 * osc(3136, n) * env_perc(n, 0.001, 0.05) \
        + 0.35 * osc(784, n) * env_perc(n, 0.003, 0.25)
    x = echo(widen(m, rng, 0.25), 0.16, 0.45, 0.28, 3, 2500)
    return reverb(x, rng, 0.9, 0.22, hi=5000), 0.0, "onset"


@sfx("signal_pulse_train_01", "脈衝串", ["signal", "pulse", "train"], 1107)
def _(rng):
    layers = []
    for i in range(5):
        f = 1175 if i % 2 == 0 else 1397
        p = lp(osc(f, N(0.05), "sq"), 3200) * env_perc(N(0.05), 0.0006, 0.011)
        p[: N(0.004)] += click(rng, 1500, 6000, 0.0005, 0.004) * 0.25
        layers.append((pan(p, -0.35 if i % 2 == 0 else 0.35), 0.065 * i, 1.0 - 0.07 * i))
    return reverb(mix(*layers), rng, 0.3, 0.15), 0.0, "onset"


# ----------------------------------------------------------------------------
# data
# ----------------------------------------------------------------------------
@sfx("data_tick_01", "資料滴答", ["data", "tick", "short"], 1201)
def _(rng):
    m = dtick(rng, 1900, 0.006, 0.6) + np.pad(thump(420, 300, 0.008), (0, 0))[: N(0.052)] * 0.5
    return reverb(widen(m, rng, 0.2), rng, 0.15, 0.12), 0.0, "onset"


@sfx("data_burst_01", "資料爆發（滴答群）", ["data", "burst", "ticks"], 1202)
def _(rng):
    layers, t = [], 0.0
    for i in range(9):
        g = 1.0 if i == 0 else rng.uniform(0.5, 0.9)
        layers.append((pan(dtick(rng, rng.choice(PENT), rng.uniform(0.004, 0.007)), rng.uniform(-0.5, 0.5)), t, g))
        t += rng.uniform(0.018, 0.035)
    return reverb(mix(*layers), rng, 0.25, 0.15), 0.0, "onset"


@sfx("data_burst_02", "封包 zip", ["data", "burst", "zip", "packet"], 1203)
def _(rng):
    step = 0.016
    layers = []
    for i in range(14):
        n = N(step)
        f = rng.uniform(700, 1900)
        s = lp(osc(f, n, "sq"), 4000) * env_asr(n, 0.001, 0.003) * (1.0 + 0.3 * np.sin(TAU * 90 * tt(n)))
        layers.append((pan(s, rng.uniform(-0.3, 0.3)), i * step, np.exp(-i * step / 0.12)))
    return echo(reverb(mix(*layers), rng, 0.25, 0.12), 0.07, 0.3, 0.18, 2), 0.0, "onset"


@sfx("data_packet_01", "封包送達", ["data", "packet", "ticks", "confirm"], 1204)
def _(rng):
    layers = [(pan(dtick(rng, f, 0.007), p), t, g) for f, p, t, g in
              [(1319, -0.3, 0.0, 1.0), (1568, 0.0, 0.045, 0.85), (1976, 0.3, 0.09, 0.8)]]
    th = thump(190, 150, 0.04)
    th[: N(0.006)] += click(rng, 600, 3000, 0.001, 0.006) * 0.3
    layers.append((st(th), 0.15, 0.6))
    return reverb(mix(*layers), rng, 0.3, 0.15), 0.0, "onset"


@sfx("data_stream_01", "資料流（滴答，循環）", ["data", "stream", "loop", "ticks"], 1211, loop=True)
def _(rng):
    n = N(2.0)
    buf = np.zeros((n, 2))
    step = n // 32
    for i in range(32):
        if rng.random() < 0.8:
            add_circ(buf, pan(dtick(rng, rng.choice(PENT), rng.uniform(0.004, 0.007)), rng.uniform(-0.6, 0.6)),
                     i * step, rng.uniform(0.5, 1.0))
        if rng.random() < 0.35:
            add_circ(buf, pan(dtick(rng, rng.choice(PENT) * 1.5, 0.003, 0.3), rng.uniform(-0.8, 0.8)),
                     i * step + step // 2, rng.uniform(0.2, 0.45))
    t = tt(n)
    car = circ_noise(rng, n, band_shape(300, 1200, 2, 4)) * (0.6 + 0.4 * np.sin(TAU * 8 * t / 2.0)) * 0.05
    buf += widen(car, rng, 0.0)
    return circ_reverb(buf, rng, 0.25, 0.15), 0.0, "onset"


@sfx("data_stream_02", "資料流（數據機顫音，循環）", ["data", "stream", "loop", "modem", "warble"], 1212, loop=True)
def _(rng):
    n = N(1.5)
    buf = np.zeros((n, 2))
    step = n // 24
    setA = [523, 659, 784, 988, 1175, 1319]
    for ch, pp in ((0, -0.45), (1, 0.45)):
        for i in range(24):
            f = rng.choice(setA) * (1 if ch == 0 else 1.5)
            s = lp(osc(f, step, "sq"), 2500) * env_asr(step, 0.004, 0.006)
            add_circ(buf, pan(s, pp), i * step, 0.5 if rng.random() < 0.85 else 0.0)
    t = tt(n)
    buf *= (0.8 + 0.2 * np.sin(TAU * 32 * t))[:, None]
    hiss = circ_noise(rng, n, band_shape(1800, 4500, 2, 4)) * (0.5 + 0.3 * np.sin(TAU * 16 * t)) * 0.03
    buf += widen(hiss, rng, 0.0)
    return circ_reverb(buf, rng, 0.2, 0.12), 0.0, "onset"


@sfx("data_stream_03", "資料流（光纖微粒，循環）", ["data", "stream", "loop", "shimmer", "fibre"], 1213, loop=True)
def _(rng):
    n = N(3.0)
    buf = np.zeros((n, 2))
    for _i in range(280):
        f = 1200 * (5200 / 1200) ** (rng.random() ** 1.8)
        g = grain(f, rng.uniform(0.008, 0.02), rng.uniform(0, TAU)) * rng.uniform(0.2, 1.0) * (1500 / f) ** 0.5
        add_circ(buf, pan(g, rng.uniform(-0.9, 0.9)), int(rng.integers(0, n)))
    for i in range(12):
        add_circ(buf, st(grain(110, 0.09)), i * (n // 12), 0.9)
    return circ_reverb(buf, rng, 0.4, 0.2), 0.0, "onset"


# ----------------------------------------------------------------------------
# mech
# ----------------------------------------------------------------------------
@sfx("mech_click_01", "機械卡扣聲", ["mech", "click"], 1301)
def _(rng):
    m = mix(click(rng, 1500, 7000, 0.0006, 0.01),
            (modal([2150, 3420, 5100], [0.004, 0.003, 0.002], [0.6, 0.35, 0.2], 0.04, np.pi / 2), 0, 0.6),
            (thump(260, 180, 0.012), 0, 0.7))[:, 0]
    return reverb(widen(m, rng, 0.2), rng, 0.12, 0.1), 0.0, "onset"


@sfx("mech_latch_01", "門閂扣上＋彈簧", ["mech", "latch", "clunk", "spring"], 1302)
def _(rng):
    layers = [click(rng, 800, 5000, 0.001, 0.012),
              (modal([640, 1730, 2890, 4100], [0.03, 0.02, 0.012, 0.008], [0.5, 0.35, 0.2, 0.1], 0.2, np.pi / 2), 0, 0.6),
              (thump(150, 95, 0.03), 0, 0.9)]
    for t, g in ((0.055, 0.3), (0.085, 0.2), (0.105, 0.12)):
        layers.append((click(rng, 1500, 6000, 0.0006, 0.006), t, g))
    n = N(0.3)
    spring = osc(880, n) * (0.5 + 0.5 * np.sin(TAU * 55 * tt(n))) * env_perc(n, 0.003, 0.08)
    layers.append((spring, 0.05, 0.14))
    m = mix(*layers)[:, 0]
    return reverb(widen(m, rng, 0.25), rng, 0.25, 0.15), 0.0, "onset"


def _servo(rng, dur, f_pts, lo, hi, gear, stop_at):
    n = N(dur)
    f = env_seg(f_pts, n)
    motor = saw(f, nh=12) * 0.5 + 0.2 * osc(f * 3.02)
    g = bp(noise(rng, n), 1500, 4000) * (0.5 + 0.5 * osc(f / 2, shape="sq")) * gear
    y = bp(motor + g, lo, hi) * env_asr(n, 0.004, 0.07)
    y *= 1.0 + 0.1 * np.sin(TAU * 23 * tt(n))
    x = pan(y, np.linspace(-0.25, 0.25, n))
    st_click = click(rng, 1200, 6000, 0.0006, 0.008) + 0.8 * np.pad(thump(240, 170, 0.01), (0, 0))[: N(0.008)]
    eng = click(rng, 1000, 5000, 0.0008, 0.008)
    return mix(x, (eng, 0.0, 1.1 * np.max(np.abs(y))), (st_click, stop_at, 0.45 * np.max(np.abs(y))))


@sfx("mech_servo_01", "伺服馬達（快）", ["mech", "servo", "motor", "move"], 1303)
def _(rng):
    x = _servo(rng, 0.42, [(0, 180), (0.08, 620), (0.30, 660), (0.42, 260)], 300, 3500, 0.5, 0.395)
    return reverb(x, rng, 0.2, 0.12), 0.0, "onset"


@sfx("mech_servo_02", "機械臂移動（慢）", ["mech", "servo", "arm", "move", "slow"], 1304)
def _(rng):
    x = _servo(rng, 0.78, [(0, 90), (0.15, 300), (0.36, 310), (0.42, 210), (0.5, 360), (0.66, 350), (0.78, 120)],
               150, 1900, 0.9, 0.74)
    return reverb(x, rng, 0.3, 0.15), 0.0, "onset"


@sfx("mech_snap_in_01", "滑入卡榫", ["mech", "snap", "slide", "insert"], 1305)
def _(rng):
    T = 0.09
    n = N(T)
    slide = svf(noise(rng, n), glide(800, 2600, n), 2.0, "bp") * np.linspace(0, 1, n) ** 2 * env_asr(n, 0.002, 0.004)
    snap = mix(click(rng, 1200, 7000, 0.0007, 0.01),
               (modal([1900, 2800], [0.006, 0.004], [0.5, 0.3], 0.05, np.pi / 2), 0, 0.6),
               (thump(220, 140, 0.018), 0, 0.9),
               (click(rng, 1500, 6000, 0.0005, 0.005), 0.035, 0.2))[:, 0]
    m = mix((slide, 0, 0.16), (snap, T))[:, 0]
    return reverb(widen(m, rng, 0.25), rng, 0.2, 0.12), T, "onset"


@sfx("mech_assemble_01", "棘輪組裝＋鎖定", ["mech", "assemble", "ratchet", "lock"], 1306)
def _(rng):
    T = 0.21
    layers = []
    for t, g in ((0.0, 0.22), (0.07, 0.25), (0.125, 0.27), (0.165, 0.28)):
        r = click(rng, 1800, 6500, 0.0005, 0.006)
        r = np.pad(r, (0, N(0.02) - len(r))) + 0.6 * modal([2400], [0.003], [1.0], 0.02, np.pi / 2)
        layers.append((r, t, g))
    clunk = mix(click(rng, 700, 5000, 0.001, 0.012),
                (modal([520, 1340, 2210, 3300], [0.05, 0.03, 0.018, 0.01], [0.5, 0.35, 0.2, 0.1], 0.3, np.pi / 2), 0, 0.6),
                (thump(130, 80, 0.04), 0, 1.0))[:, 0]
    layers.append((clunk, T, 1.0))
    m = mix(*layers)[:, 0]
    return reverb(widen(m, rng, 0.25), rng, 0.35, 0.16), T, "onset"


@sfx("mech_clunk_01", "重零件落定", ["mech", "clunk", "heavy", "drop"], 1307)
def _(rng):
    n = N(0.15)
    slap = lp(noise(rng, n), 900) * env_perc(n, 0.0005, 0.02)
    m = mix((thump(110, 60, 0.06), 0, 1.0), (slap, 0, 0.5), (click(rng, 500, 3500, 0.001, 0.01), 0, 0.5),
            (modal([310, 742, 1180], [0.12, 0.07, 0.04], [0.5, 0.3, 0.2], 0.6, np.pi / 2), 0, 0.3))[:, 0]
    return reverb(widen(m, rng, 0.2), rng, 0.5, 0.2, lo=120, hi=3500), 0.0, "onset"


# ----------------------------------------------------------------------------
# boot
# ----------------------------------------------------------------------------
def _fan(rng, dur, f_lo, f_hi, spin_tau, air_lo, air_hi, tonal=0.12, air=0.35):
    n = N(dur)
    t = tt(n)
    r = 1.0 - np.exp(-t / spin_tau)
    fb = f_lo + (f_hi - f_lo) * r
    tone = harm(fb, amps=[1, 0.5, 0.3, 0.2]) * tonal * r
    a = lp(svf(noise(rng, n, "pink"), air_lo + (air_hi - air_lo) * r, 0.7, "bp"), 4500) * r ** 1.5 * air
    return widen(tone + a, rng, 0.4, 20.0)


@sfx("boot_old_pc_01", "老電腦開機（繼電器＋風扇＋嗶）", ["boot", "power-on", "old-pc", "fan", "post-beep", "hdd"], 1401,
     fade=0.3)
def _(rng):
    T0 = 0.005
    relay = mix(click(rng, 600, 4500, 0.0015, 0.015), (thump(140, 70, 0.035), 0, 0.9),
                (modal([900, 2300], [0.02, 0.01], [0.3, 0.2], 0.1, np.pi / 2), 0, 0.5))[:, 0]
    n = N(2.95)
    t = tt(n)
    hum = (osc(120, n) + 0.5 * osc(180, n)) * 0.04 * np.clip(t / 0.3, 0, 1)
    fwh = 200 + 520 * (1 - np.exp(-t / 1.1))
    hdd = (osc(fwh) + 0.4 * osc(fwh * 2)) * 0.035 * np.clip(t / 0.5, 0, 1)
    layers = [(relay, T0, 1.0), (click(rng, 800, 4000, 0.001, 0.01), T0 + 0.115, 0.3),
              (_fan(rng, 2.95, 30, 220, 0.7, 300, 1200), T0, 1.0), (st(hum + hdd), T0, 1.0)]
    for ts in np.sort(rng.uniform(1.25, 2.05, 11)):
        s = click(rng, 700, 2500, 0.002, 0.012) + 0.5 * thump(300, 200, 0.006, 0.012)
        layers.append((pan(s, rng.uniform(-0.3, 0.3)), float(ts), rng.uniform(0.1, 0.22)))
    nb = N(0.17)
    beep = lp(osc(990, nb, "sq"), 3200) * env_asr(nb, 0.002, 0.008)
    layers.append((reverb(st(beep), rng, 0.25, 0.2), 2.25, 0.5))
    return fade_out(mix(*layers)[: N(3.0)], 0.35), T0, "onset"


@sfx("boot_modern_pc_01", "現代安靜電腦開機（輕觸＋氣流＋雙音）", ["boot", "power-on", "modern", "quiet", "chime"], 1402,
     fade=0.2)
def _(rng):
    T0 = 0.004
    btn = mix(click(rng, 1500, 5000, 0.0005, 0.006), (thump(320, 240, 0.008), 0, 0.9))[:, 0]
    n = N(2.3)
    t = tt(n)
    air = lp(svf(noise(rng, n, "pink"), 250 + 650 * (1 - np.exp(-t / 0.6)), 0.6, "lp"), 3000) * np.clip(t / 1.1, 0, 1) ** 1.5 * 0.1
    air *= env_asr(n, 0, 0.6)
    sub = osc(glide(52, 66, n), n) * env_gauss(n, 0.35, 0.16) * 0.22
    ch = mix((bell(659.3, 1.0, 0.33, 0.4), 0.0, 0.5), (bell(987.8, 1.1, 0.4, 0.38), 0.18, 0.5))
    ch = reverb(widen(ch[:, 0], rng, 0.25), rng, 0.9, 0.3, hi=5000)
    x = mix((btn, T0, 0.6), (widen(air, rng, 0.5, 20), T0), (st(sub), T0), (ch, 1.25))
    return fade_out(x[: N(2.9)], 0.5), T0, "onset"


@sfx("boot_tiny_device_01", "小裝置開機（微馬達＋三音）", ["boot", "power-on", "tiny", "device", "cute", "arpeggio"], 1403,
     fade=0.1)
def _(rng):
    T0 = 0.003
    c = mix(click(rng, 2500, 7000, 0.0004, 0.005), (modal([1900], [0.004], [1.0], 0.03, np.pi / 2), 0, 0.7))[:, 0]
    n = N(0.55)
    t = tt(n)
    f = glide(900, 2400, n, "fast")
    whirr = osc(f) * (0.6 + 0.4 * np.sin(TAU * 70 * t)) * 0.1 * env_asr(n, 0.03, 0.2)
    whirr += bp(noise(rng, n), 3000, 6000) * 0.02 * env_asr(n, 0.05, 0.2)
    layers = [(c, T0, 0.6), (widen(whirr, rng, 0.3), T0 + 0.03)]
    for i, (tp, f0) in enumerate(((0.56, 880), (0.64, 880), (0.72, 1047))):
        layers.append((blip(f0, 0.04, 0.008, 0.001, 0.1), tp, 0.18))
    for i, (tp, f0, tau) in enumerate(((1.0, 1047, 0.05), (1.12, 1319, 0.05), (1.24, 1568, 0.16))):
        nn = N(tau * 6)
        p = bp(osc(f0, nn, "sq"), 800, 3000) * env_perc(nn, 0.0015, tau)
        layers.append((pan(p, (-0.3, 0.0, 0.3)[i]), tp, 0.5))
    x = mix(*layers)
    return echo(reverb(x, rng, 0.4, 0.15), 0.12, 0.3, 0.12, 2), T0, "onset"


# ----------------------------------------------------------------------------
# compute
# ----------------------------------------------------------------------------
@sfx("compute_accent_01", "運算顆粒爆發", ["compute", "accent", "granular", "chatter"], 1501)
def _(rng):
    layers = [(st(dtick(rng, 1568, 0.006)), 0.0, 1.0), (st(thump(160, 120, 0.05, 0.3, 0.002)), 0.0, 0.5)]
    for _i in range(70):
        tp = min(-np.log(rng.random()) * 0.09, 0.36)
        f = 700 * (3200 / 700) ** rng.random()
        layers.append((pan(grain(f, rng.uniform(0.006, 0.018)), rng.uniform(-0.8, 0.8)), tp,
                       rng.uniform(0.25, 0.7) * (1200 / f) ** 0.4))
    return reverb(mix(*layers), rng, 0.3, 0.18), 0.0, "onset"


@sfx("compute_accent_02", "運算琶音（思考完成）", ["compute", "accent", "arpeggio", "think"], 1502)
def _(rng):
    notes = [523, 587, 659, 784, 880, 1047, 1175, 1319, 1568, 1760, 2093, 2349]
    layers = []
    for i, f in enumerate(notes):
        b = fm_blip(f, 0.09, 0.02, 1.2, 2.0, 0.008, 0.0008)
        layers.append((pan(b, -0.6 + 1.2 * i / 11), 0.028 * i, (1.0 if i == 0 else 0.8) * (700 / f) ** 0.35))
    return echo(reverb(mix(*layers), rng, 0.35, 0.15), 0.084, 0.4, 0.22, 3), 0.0, "onset"


@sfx("compute_accent_03", "故障顆粒（glitch）", ["compute", "accent", "glitch", "crunch"], 1503)
def _(rng):
    n = N(0.3)
    k = N(0.012)
    steps = int(np.ceil(n / k))
    fc = np.repeat(rng.uniform(400, 3000, steps), k)[:n]
    gate = np.repeat((rng.random(steps) < 0.7).astype(float), k)[:n]
    gate[:k] = 1.0
    gate = np.minimum(gate, 1.0)
    gs = np.convolve(gate, np.hanning(N(0.0015)) / np.sum(np.hanning(N(0.0015))), mode="same")
    gs[: k // 2] = 1.0
    y = svf(noise(rng, n), fc, 4.0, "bp") * 1.6 + lp(osc(80, n, "sq"), 400) * 0.6
    y = softclip(y * gs * np.exp(-tt(n) / 0.15), 1.5) * C.end_taper(n, 0.2, 0.05)
    y[: N(0.005)] += click(rng, 1000, 5000, 0.0007, 0.005) * 0.6
    return reverb(widen(y, rng, 0.4), rng, 0.25, 0.15), 0.0, "onset"


@sfx("compute_accent_04", "運算完成微光叮", ["compute", "accent", "shimmer", "ding", "ready"], 1504)
def _(rng):
    layers = []
    for i, f in enumerate((1175, 1568, 1760, 2349)):
        b = bell(f, 1.0, 0.35, 0.3, warm=False)
        b *= 1.0 - 0.3 * (0.5 + 0.5 * np.sin(TAU * 14 * tt(len(b)) + i))
        layers.append((pan(b, (-0.2, 0.3, -0.4, 0.4)[i]), 0.015 * i, (1.0, 0.6, 0.5, 0.3)[i]))
    layers.append((st(click(rng, 1500, 6000, 0.0006, 0.006)), 0.0, 0.25))
    return reverb(mix(*layers), rng, 0.9, 0.3, hi=5500), 0.0, "onset"


@sfx("compute_bed_01", "運算顆粒底（循環）", ["compute", "bed", "loop", "granular", "chatter"], 1511, loop=True)
def _(rng):
    n = N(3.0)
    buf = np.zeros((n, 2))
    for _i in range(430):
        f = 500 * (3500 / 500) ** (rng.random() ** 1.5)
        g = grain(f, rng.uniform(0.005, 0.014), rng.uniform(0, TAU)) * rng.uniform(0.3, 1.0) * (1000 / f) ** 0.5
        add_circ(buf, pan(g, rng.uniform(-0.9, 0.9)), int(rng.integers(0, n)))
    for i in range(8):
        add_circ(buf, st(grain(70, 0.12)), i * (n // 8), 1.1)
    buf += widen(circ_noise(rng, n, band_shape(200, 1500, 2, 4)) * 0.04, rng, 0.0)
    return circ_reverb(buf, rng, 0.3, 0.15), 0.0, "onset"


@sfx("compute_bed_02", "晶片微光底（循環）", ["compute", "bed", "loop", "shimmer", "pulse"], 1512, loop=True)
def _(rng):
    T = 4.0
    n = N(T)
    t = tt(n)
    buf = np.zeros((n, 2))
    for f in (1047, 1319, 1568, 2093, 2637, 3136, 4186, 5274, 6272):
        fs = round(f * T) / T
        for ch in (0, 1):
            m = int(rng.integers(3, 12))
            am = (0.5 + 0.5 * np.sin(TAU * m * t / T + rng.uniform(0, TAU))) ** 2
            buf[:, ch] += np.sin(TAU * fs * t + rng.uniform(0, TAU)) * am * 0.5 * (1047 / f) ** 1.2
    for i in range(64):
        fcn = rng.uniform(600, 2400)
        k = N(0.04)
        g = bp(rng.standard_normal(k + 400), fcn * 0.85, fcn * 1.15)[400:] * np.hanning(k)
        add_circ(buf, pan(g, rng.uniform(-0.7, 0.7)), i * (n // 64), 0.9 * rng.uniform(0.4, 1.0))
    sub = np.sin(TAU * 55 * t) * (0.5 + 0.5 * np.sin(TAU * 8 * t / T)) ** 2 * 0.9
    buf += st(sub)
    return circ_reverb(buf, rng, 0.5, 0.2), 0.0, "onset"


# ----------------------------------------------------------------------------
# ui
# ----------------------------------------------------------------------------
def _uiclick(rng, res_f, body_f, lo, hi, res_tau=0.0035, body_tau=0.008, res_g=0.7, body_g=0.5, ctau=0.0005):
    return mix(click(rng, lo, hi, ctau, 0.006),
               (modal([res_f], [res_tau], [1.0], 0.03, np.pi / 2), 0, res_g),
               (modal([body_f], [body_tau], [1.0], 0.05), 0, body_g))[:, 0]


@sfx("ui_click_01", "介面點擊 A", ["ui", "click"], 1601, fade=0.01)
def _(rng):
    return reverb(widen(_uiclick(rng, 1900, 330, 1800, 7000), rng, 0.15), rng, 0.08, 0.08), 0.0, "onset"


@sfx("ui_click_02", "介面點擊 B（低）", ["ui", "click", "alt"], 1602, fade=0.01)
def _(rng):
    m = _uiclick(rng, 1450, 240, 1200, 5000, 0.005, 0.011, 0.7, 0.6, 0.0007)
    return reverb(widen(m, rng, 0.15), rng, 0.08, 0.08), 0.0, "onset"


@sfx("ui_click_03", "介面輕觸", ["ui", "click", "tap", "soft"], 1603, fade=0.01)
def _(rng):
    m = mix(click(rng, 600, 3000, 0.001, 0.008), (modal([190], [0.012], [1.0], 0.07), 0, 0.8))[:, 0]
    return reverb(widen(m, rng, 0.15), rng, 0.1, 0.1), 0.0, "onset"


@sfx("ui_pop_01", "介面泡泡 pop", ["ui", "pop", "bubble"], 1604, fade=0.015)
def _(rng):
    n = N(0.055)
    m = osc(glide(320, 1100, n)) * env_perc(n, 0.0006, 0.016) * env_asr(n, 0, 0.01)
    m[: N(0.004)] += click(rng, 800, 4000, 0.0005, 0.004) * 0.3
    return reverb(widen(m, rng, 0.2), rng, 0.15, 0.12), 0.0, "onset"


@sfx("ui_toggle_01", "介面開關切換", ["ui", "toggle", "switch"], 1605, fade=0.012)
def _(rng):
    a = _uiclick(rng, 1100, 220, 1000, 5000, 0.005, 0.01)
    b = _uiclick(rng, 1650, 300, 1500, 6000, 0.004, 0.008)
    return reverb(mix((pan(a, -0.1), 0.0), (pan(b, 0.1), 0.07, 0.85)), rng, 0.1, 0.08), 0.0, "onset"


@sfx("ui_confirm_01", "介面確認（上行雙音）", ["ui", "confirm", "ok", "success"], 1606)
def _(rng):
    m = mix((bell(880, 0.4, 0.09, 0.35), 0.0, 1.0), (bell(1318.5, 0.6, 0.14, 0.35), 0.1, 0.9),
            (click(rng, 1200, 5000, 0.0006, 0.005), 0.0, 0.2))[:, 0]
    return reverb(widen(m, rng, 0.25), rng, 0.5, 0.2), 0.0, "onset"


@sfx("ui_error_01", "介面錯誤（下行雙音，柔和）", ["ui", "error", "deny", "soft"], 1607)
def _(rng):
    def note(f, d):
        n = N(d)
        return lp(osc(f, n, "sq") + osc(f * 1.012, n, "sq"), 1400) * env_asr(n, 0.0025, 0.035)
    m = mix((note(294, 0.13), 0.0, 1.0), (note(233, 0.17), 0.15, 0.95))[:, 0]
    return reverb(widen(m, rng, 0.2), rng, 0.25, 0.12), 0.0, "onset"


@sfx("ui_tick_01", "介面細滴答", ["ui", "tick", "tiny"], 1608, fade=0.008)
def _(rng):
    m = mix((modal([1750, 2620], [0.003, 0.002], [1.0, 0.3], 0.025, np.pi / 2), 0, 1.0),
            (click(rng, 2000, 7000, 0.0004, 0.004), 0, 0.5))[:, 0]
    return reverb(widen(m, rng, 0.1), rng, 0.06, 0.06), 0.0, "onset"


@sfx("ui_select_01", "介面選取（撥弦）", ["ui", "select", "pluck"], 1609)
def _(rng):
    n = N(0.2)
    f = glide(660, 990, n, "fast")
    ph = C.phase_of(f)
    m = (np.sin(ph + 0.9 * np.exp(-tt(n) / 0.02) * np.sin(3 * ph)) + 0.3 * osc(f, shape="tri")) * env_perc(n, 0.0008, 0.05)
    m[: N(0.004)] += click(rng, 1200, 5000, 0.0005, 0.004) * 0.25
    return echo(reverb(widen(m, rng, 0.2), rng, 0.3, 0.14), 0.07, 0.3, 0.2, 2), 0.0, "onset"


# ----------------------------------------------------------------------------
# move
# ----------------------------------------------------------------------------
@sfx("move_whoosh_fast_01", "快速咻（左到右）", ["move", "whoosh", "fast"], 1701, fin=0.005)
def _(rng):
    x = whoosh(rng, 0.45, 0.16, 0.05, 0.08, [(0, 400), (0.16, 1700), (0.45, 550)], 1.2, -0.7, 0.7)
    return reverb(x, rng, 0.3, 0.12), 0.16, "peak"


@sfx("move_whoosh_fast_02", "快速咻（都卜勒，右到左）", ["move", "whoosh", "fast", "doppler", "tonal"], 1702, fin=0.005)
def _(rng):
    x = whoosh(rng, 0.5, 0.2, 0.06, 0.09, [(0, 800), (0.2, 1800), (0.5, 400)], 1.0, 0.6, -0.6)
    n = len(x)
    f = env_seg([(0, 900), (0.15, 880), (0.26, 540), (0.5, 520)], n)
    tone = sum(osc(f * d) for d in (1.0, 1.007, 1.5)) / 3 * agauss(n, 0.2, 0.06, 0.09) * 0.3
    x += bal(st(tone), np.linspace(0.6, -0.6, n)) * np.max(np.abs(x))
    return reverb(x, rng, 0.3, 0.12), 0.2, "peak"


@sfx("move_whoosh_slow_01", "慢速氣流咻", ["move", "whoosh", "slow", "airy"], 1703, fin=0.02, fade=0.08)
def _(rng):
    x = whoosh(rng, 1.3, 0.65, 0.25, 0.3, [(0, 200), (0.65, 1100), (1.3, 250)], 0.8, -0.5, 0.5)
    n = len(x)
    x += widen(lp(noise(rng, n, "brown"), 300) * agauss(n, 0.65, 0.3, 0.3) * 0.25 * np.max(np.abs(x)), rng, 0.3)
    return reverb(x, rng, 0.5, 0.15), 0.65, "peak"


@sfx("move_swish_01", "短促揮動 swish", ["move", "swish", "short", "thin"], 1704, fin=0.003)
def _(rng):
    x = whoosh(rng, 0.22, 0.08, 0.025, 0.04, [(0, 2500), (0.08, 6200), (0.22, 3200)], 1.5, -0.3, 0.3, "white", 0.3)
    return reverb(x, rng, 0.2, 0.1), 0.08, "peak"


@sfx("move_slide_in_01", "滑入到位", ["move", "slide", "in", "arrive"], 1705, fin=0.01)
def _(rng):
    T = 0.42
    n = N(T)
    f = glide(180, 520, n, "late")
    amp = np.linspace(0, 1, n) ** 1.5 * env_asr(n, 0.01, 0.012)
    y = (osc(f, shape="tri") * 0.5 + svf(noise(rng, n), f * 4, 1.5, "bp") * 0.9) * amp
    stop = mix(click(rng, 700, 4000, 0.0008, 0.008), (thump(200, 120, 0.02), 0, 1.0))[:, 0]
    x = mix((bal(widen(y, rng, 0.3), np.linspace(-0.6, 0.0, n)), 0, 0.3), (st(stop), T, 1.0))
    return reverb(x, rng, 0.25, 0.14), T, "onset"


@sfx("move_slide_out_01", "滑出離場", ["move", "slide", "out", "leave"], 1706)
def _(rng):
    n = N(0.45)
    f = glide(520, 160, n, "exp")
    amp = env_perc(n, 0.002, 0.16) * env_asr(n, 0, 0.1)
    y = (osc(f, shape="tri") * 0.5 + svf(noise(rng, n), f * 4, 1.5, "bp") * 0.9) * amp
    y[: N(0.006)] += click(rng, 900, 5000, 0.0006, 0.006) * 0.7
    x = bal(widen(y, rng, 0.3), np.linspace(0.0, 0.7, n))
    return reverb(x, rng, 0.3, 0.14), 0.0, "onset"


# ----------------------------------------------------------------------------
# transition
# ----------------------------------------------------------------------------
def _riser_noise(rng, T, f0, f1, q, power):
    n = N(T)
    fc = glide(f0, f1, n, "late")
    return svf(svf(noise(rng, n, "pink"), fc, q, "bp"), fc, q, "bp") * np.linspace(0, 1, n) ** power


def _impact(rng, f0, f1, tau, dur, slap_lp=1800, slap=0.7):
    n = N(dur)
    sub = softclip(osc(glide(f0, f1, n, "fast")) * env_perc(n, 0.001, tau) * 1.4, 1.3)
    ns = N(0.25)
    sl = lp(noise(rng, ns), slap_lp) * env_perc(ns, 0.0004, 0.03)
    return mix((sub, 0, 1.0), (sl, 0, slap), (click(rng, 500, 4500, 0.001, 0.01), 0, 0.9),
               (modal([180, 263], [0.15, 0.1], [0.5, 0.35], 0.8, np.pi / 2), 0, 0.3))[:, 0]


@sfx("transition_riser_impact_01", "上升鋪陳＋重擊", ["transition", "riser", "impact"], 4101, fade=0.15)
def _(rng):
    R = 1.6
    n = N(R)
    t = tt(n)
    rz = _riser_noise(rng, R, 300, 5000, 2.0, 2.2)
    fr = glide(110, 440, n, "late")
    tone = sum(osc(fr * d) for d in (1.0, 1.5, 2.01)) / 3 * np.linspace(0, 1, n) ** 2.2 * 0.5
    trem = 1.0 - 0.25 * (0.5 + 0.5 * np.sin(C.phase_of(glide(4, 16, n, "late"))))
    r = (rz + tone) * trem
    k = N(0.045)
    r[-k:] *= 0.5 + 0.5 * np.cos(np.pi * np.arange(k) / (k - 1))
    r = widen(r, rng, 0.5, 20) * (0.36 / np.max(np.abs(r)))
    imp = _impact(rng, 95, 42, 0.28, 1.0, 2600, 1.1)
    imp = reverb(widen(imp, rng, 0.2), rng, 1.1, 0.3, lo=150, hi=4000)
    return mix((r, 0.0), (imp, R)), R, "onset"


@sfx("transition_sweep_up_01", "噪音上掃", ["transition", "sweep", "up", "noise"], 4102, fade=0.12, fin=0.02)
def _(rng):
    T = 1.2
    y = _riser_noise(rng, T, 250, 6000, 1.5, 1.8)
    y = fade_out(y, 0.012)
    return reverb(widen(y, rng, 0.5, 20), rng, 0.45, 0.1), T, "end"


@sfx("transition_sweep_down_01", "噪音下掃", ["transition", "sweep", "down", "noise"], 4103, fade=0.15)
def _(rng):
    n = N(1.0)
    f = glide(6000, 200, n, "exp")
    y = svf(svf(noise(rng, n, "pink"), f, 1.5, "bp"), f, 1.5, "bp") * env_perc(n, 0.002, 0.33)
    y += osc(glide(880, 110, n, "exp")) * env_perc(n, 0.002, 0.3) * 0.2 * np.max(np.abs(y))
    y[: N(0.006)] += click(rng, 1500, 6000, 0.0008, 0.006) * 0.5 * np.max(np.abs(y))
    return reverb(widen(y, rng, 0.5, 20), rng, 0.5, 0.15), 0.0, "onset"


@sfx("transition_reverse_suck_01", "反向吸入", ["transition", "reverse", "suck"], 4104, fade=0.008, fin=0.03)
def _(rng):
    hit = mix((bell(330, 0.4, 0.2, 0.5), 0, 0.5), (bell(495, 0.4, 0.2, 0.5), 0, 0.4), (bell(660, 0.4, 0.2, 0.5), 0, 0.3),
              (lp(noise(rng, N(0.1)), 3000) * env_perc(N(0.1), 0.001, 0.02), 0, 0.6))[:, 0]
    w = reverb(widen(hit, rng, 0.3), rng, 1.5, 1.2, lo=200, hi=5000)[N(0.035): N(0.985)]
    w = w * np.exp(-tt(len(w)) / 0.35)[:, None]
    x = w[::-1].copy()
    return fade_out(x, 0.01), 0.95, "end"


@sfx("transition_sub_drop_01", "低頻下墜", ["transition", "sub", "drop", "bass"], 4105, fade=0.2)
def _(rng):
    n = N(1.3)
    sub = softclip(osc(glide(130, 32, n, "exp")) * env_perc(n, 0.0015, 0.5) * 1.6, 1.5)
    air = lp(noise(rng, n), 500) * env_perc(n, 0.001, 0.2) * 0.25
    m = mix((sub + air, 0, 1.0), (click(rng, 500, 2500, 0.001, 0.01), 0, 0.5), (thump(200, 90, 0.03), 0, 0.6))[:, 0]
    return reverb(widen(m, rng, 0.15), rng, 0.6, 0.15, lo=120, hi=3000), 0.0, "onset"


@sfx("transition_riser_tonal_01", "音調上升鋪陳", ["transition", "riser", "tonal", "build"], 4106, fade=0.12, fin=0.02)
def _(rng):
    T = 1.4
    n = N(T)
    x = np.linspace(0, 1, n)
    y = np.zeros(n)
    for f0 in (110, 165, 220.5, 331):
        y += saw(glide(f0, f0 * 2, n, "late"), nh=20) / 4
    y = svf(y, glide(400, 5000, n, "late"), 1.2, "lp")
    depth = 0.4 * np.clip((T - tt(n)) / 0.25, 0, 1)
    y *= x ** 1.8 * (1.0 - depth * (0.5 + 0.5 * np.sin(C.phase_of(glide(5, 28, n, "late")))))
    y += _riser_noise(rng, T, 400, 4500, 1.5, 2.5) * 0.25 * np.max(np.abs(y))
    y = fade_out(y, 0.012)
    return reverb(widen(y, rng, 0.45, 20), rng, 0.5, 0.1), T, "end"


# ----------------------------------------------------------------------------
# char
# ----------------------------------------------------------------------------
def _syll(rng, f0, va, vb, dur, contour, shift=1.2, attack=0.0025, rel=0.35, plosive=0.5):
    n = N(dur)
    f = f0 * env_seg(contour, n)
    v = voice(f, va, vb, shift) * env_asr(n, attack, dur * rel)
    if plosive:
        c = click(rng, 500, 2500, 0.0015, 0.008) * plosive
        v[: len(c)] += c
    return v


@sfx("char_pop_in_01", "角色蹦出", ["char", "pop", "appear", "cute"], 1801)
def _(rng):
    n = N(0.07)
    m = osc(glide(380, 1250, n)) * env_perc(n, 0.0006, 0.02) * env_asr(n, 0, 0.012)
    m[: N(0.004)] += click(rng, 800, 4000, 0.0005, 0.004) * 0.3
    x = mix((widen(m, rng, 0.2), 0.0), (pan(bell(2093, 0.4, 0.08, 0.3, warm=False), 0.2), 0.05, 0.22))
    return reverb(x, rng, 0.3, 0.15), 0.0, "onset"


_TALK = [  # f0, vowel a -> b, dur, contour
    (392, "a", "a", 0.11, [(0, 1.08), (0.11, 0.94)]),
    (466, "o", "a", 0.12, [(0, 1.0), (0.12, 1.12)]),
    (523, "e", "e", 0.10, [(0, 0.97), (0.04, 1.05), (0.10, 0.96)]),
    (622, "i", "e", 0.09, [(0, 1.06), (0.09, 0.95)]),
    (349, "u", "o", 0.14, [(0, 0.96), (0.14, 1.1)]),
]
for _i, (_f0, _va, _vb, _d, _ct) in enumerate(_TALK, start=1):
    def _mk(f0=_f0, va=_va, vb=_vb, d=_d, ct=_ct):
        def g(rng):
            return widen(_syll(rng, f0, va, vb, d, ct), rng, 0.12, 6.0), 0.0, "onset"
        return g
    sfx(f"char_talk_{_i:02d}", f"角色碎語音節 {_i}（{_va}／{_f0} Hz）", ["char", "talk", "syllable", "blip", _va], 1810 + _i,
        fade=0.02)(_mk())


@sfx("char_jump_01", "角色跳躍 boing", ["char", "jump", "boing", "spring"], 1821)
def _(rng):
    n = N(0.38)
    t = tt(n)
    f = glide(240, 620, n, "fast") * (1.0 + 0.12 * np.sin(TAU * 28 * t) * np.exp(-t / 0.12))
    m = (osc(f) + 0.3 * osc(f * 2)) * env_perc(n, 0.0015, 0.11)
    m[: N(0.03)] += thump(180, 110, 0.012, 0.03) * 0.5
    m[: N(0.005)] += click(rng, 600, 3500, 0.0006, 0.005) * 0.35
    return reverb(widen(m, rng, 0.2), rng, 0.25, 0.13), 0.0, "onset"


@sfx("char_surprise_01", "角色驚訝", ["char", "surprise", "emote"], 1822)
def _(rng):
    n = N(0.16)
    v = voice(glide(520, 1150, n, "late"), "o", "i", 1.2) * env_asr(n, 0.0025, 0.03)
    v[: N(0.008)] += click(rng, 500, 2500, 0.0015, 0.008) * 0.5
    x = mix((widen(v, rng, 0.15), 0.0),
            (pan(blip(1760, 0.08, 0.02, 0.001), -0.25), 0.19, 0.35), (pan(blip(2349, 0.1, 0.03, 0.001), 0.25), 0.26, 0.3))
    return reverb(x, rng, 0.3, 0.14), 0.0, "onset"


@sfx("char_happy_01", "角色開心（三連音）", ["char", "happy", "emote", "joy"], 1823)
def _(rng):
    a = _syll(rng, 523, "a", "a", 0.08, [(0, 0.97), (0.08, 1.05)])
    b = _syll(rng, 659, "e", "e", 0.08, [(0, 0.97), (0.08, 1.05)], plosive=0.4)
    c = _syll(rng, 784, "i", "a", 0.17, [(0, 0.97), (0.06, 1.06), (0.17, 1.02)], plosive=0.4, rel=0.5)
    x = mix((widen(a, rng, 0.12, 6), 0.0), (widen(b, rng, 0.12, 6), 0.09, 0.95), (widen(c, rng, 0.12, 6), 0.18, 0.95),
            (pan(bell(1568, 0.5, 0.12, 0.3, warm=False), 0.3), 0.2, 0.15))
    return reverb(x, rng, 0.35, 0.15), 0.0, "onset"


@sfx("char_sad_01", "角色難過（下滑）", ["char", "sad", "emote", "aww"], 1824)
def _(rng):
    n = N(0.6)
    t = tt(n)
    f = glide(440, 277, n, "exp") * (1.0 + 0.02 * np.clip(t / 0.3, 0, 1) * np.sin(TAU * 5.5 * t))
    v = voice(f, "o", "u", 1.15) * env_asr(n, 0.002, 0.3) * np.linspace(1.0, 0.6, n)
    v[: N(0.008)] += click(rng, 500, 2500, 0.0015, 0.008) * 0.55
    return reverb(widen(v, rng, 0.15), rng, 0.4, 0.15), 0.0, "onset"


@sfx("char_land_01", "角色落地", ["char", "land", "thud", "soft"], 1825)
def _(rng):
    ns = N(0.08)
    m = mix((thump(160, 70, 0.04), 0, 1.0), (lp(noise(rng, ns), 600) * env_perc(ns, 0.0005, 0.02), 0, 0.6),
            (click(rng, 500, 3000, 0.0008, 0.006), 0, 0.4),
            (osc(glide(900, 700, N(0.05))) * env_asr(N(0.05), 0.005, 0.03), 0.035, 0.15))[:, 0]
    return reverb(widen(m, rng, 0.2), rng, 0.2, 0.12), 0.0, "onset"


@sfx("char_think_01", "角色疑惑（嗯？）", ["char", "think", "hmm", "emote"], 1826)
def _(rng):
    n = N(0.4)
    f = 330 * env_seg([(0, 1.0), (0.15, 0.92), (0.4, 1.3)], n)
    v = voice(f, "u", "o", 1.05) * env_asr(n, 0.004, 0.1)
    v[: N(0.008)] += click(rng, 500, 2500, 0.0015, 0.008) * 0.55
    return reverb(widen(v, rng, 0.15), rng, 0.3, 0.13), 0.0, "onset"


# ----------------------------------------------------------------------------
# hit
# ----------------------------------------------------------------------------
@sfx("hit_soft_boom_01", "柔和低鳴 boom", ["hit", "boom", "soft", "accent"], 1901, fade=0.2)
def _(rng):
    n = N(1.2)
    ns = N(0.4)
    m = mix((osc(glide(85, 45, n, "fast")) * env_perc(n, 0.002, 0.3), 0, 1.0),
            (lp(noise(rng, ns), 700) * env_perc(ns, 0.0005, 0.06), 0, 0.5),
            (click(rng, 400, 1800, 0.0012, 0.01), 0, 0.35))[:, 0]
    return reverb(widen(m, rng, 0.15), rng, 1.0, 0.25, lo=100, hi=2500), 0.0, "onset"


@sfx("hit_braam_lite_01", "輕量 braam", ["hit", "braam", "brass", "accent"], 1902, fade=0.25)
def _(rng):
    n = N(1.4)
    t = tt(n)
    y = sum(saw(f, n, nh=30) * g for f, g in ((55, 1.0), (55.4, 0.9), (110.3, 0.6), (82.5, 0.4)))
    fc = env_seg([(0, 900), (0.008, 2200), (0.5, 1300), (1.4, 450)], n)
    y = svf(y, fc, 1.1, "lp")
    y = softclip(y * 0.6, 2.0) * env_seg([(0, 0), (0.0015, 1), (0.5, 0.85), (1.4, 0.0)], n) ** 1.5
    y += osc(55, n) * env_perc(n, 0.003, 0.5) * 0.6
    y[: N(0.012)] += click(rng, 500, 3500, 0.001, 0.012) * 1.2
    y *= 1.0 + 0.06 * np.sin(TAU * 5.3 * t)
    return reverb(widen(y, rng, 0.35, 20), rng, 0.8, 0.2, lo=120, hi=3500), 0.0, "onset"


@sfx("hit_cymbal_swell_01", "鈸漸強（止於最高點）", ["hit", "cymbal", "swell", "build"], 1903, fade=0.1, fin=0.03)
def _(rng):
    T = 1.7
    n = N(T)
    x = np.linspace(0, 1, n)
    part = np.zeros(n)
    for f in rng.uniform(2600, 9500, 14):
        part += osc(f, n, "sq") * rng.uniform(0.5, 1.0)
    metal = hp(part * osc(rng.uniform(1100, 1500), n), 3500) / 6
    wash = bp(noise(rng, n), 4500, 11000)
    y = (0.6 * metal + 0.8 * wash) * np.exp(4.2 * (x - 1.0))
    y = lp(svf(y, glide(4000, 12000, n), 0.7, "lp"), 12000, 4)
    y *= 1.0 + 0.1 * np.sin(TAU * 7 * tt(n))
    y = fade_out(y, 0.015)
    return reverb(widen(y, rng, 0.5, 20), rng, 0.5, 0.1, lo=1500, hi=9000), T, "end"


@sfx("hit_deep_impact_01", "深沉重擊", ["hit", "impact", "deep", "accent"], 1904, fade=0.3)
def _(rng):
    n = N(1.8)
    nd = N(0.9)
    sub = softclip(osc(glide(60, 30, n, "fast")) * env_perc(n, 0.001, 0.5) * 1.6, 1.4)
    m = mix((sub, 0, 1.0), (lp(noise(rng, nd), 2500) * env_perc(nd, 0.0004, 0.04), 0, 0.7),
            (click(rng, 500, 4000, 0.001, 0.01), 0, 0.5),
            (modal([98, 147, 220], [0.3, 0.25, 0.2], [0.5, 0.4, 0.25], 1.2, np.pi / 2), 0, 0.3),
            (bp(noise(rng, nd), 400, 2000) * env_perc(nd, 0.002, 0.25), 0, 0.12))[:, 0]
    return reverb(widen(m, rng, 0.2), rng, 1.8, 0.3, lo=100, hi=3500), 0.0, "onset"


@sfx("hit_sparkle_chime_01", "閃亮風鈴", ["hit", "sparkle", "chime", "magic"], 1905, fade=0.2)
def _(rng):
    layers, t = [], 0.0
    for i, f in enumerate((1047, 1175, 1319, 1568, 1760, 2093, 2349)):
        b = bell(f, 0.9, 0.25, 0.3, warm=False)
        layers.append((pan(b, rng.uniform(-0.6, 0.6)), t, (1.0 if i == 0 else 0.8) * (1047 / f) ** 0.8))
        t += rng.uniform(0.035, 0.055)
    layers.append((st(click(rng, 1500, 6000, 0.0006, 0.005)), 0.0, 0.2))
    return reverb(mix(*layers), rng, 1.0, 0.3, hi=6000), 0.0, "onset"


@sfx("hit_brand_chime_01", "品牌三音暖鐘（片尾）", ["hit", "brand", "chime", "bell", "outro", "logo"], 1906, fade=0.4)
def _(rng):
    layers = []
    for i, (f, tau, t0) in enumerate(((523.25, 0.7, 0.0), (659.25, 0.8, 0.2), (783.99, 1.1, 0.4))):
        b = bell(f, 2.4, tau, 0.42) + 0.5 * bell(f * 1.003, 2.4, tau, 0.3)
        b[: N(0.004)] += click(rng, 800, 3500, 0.0008, 0.004) * 0.15
        layers.append((pan(lp(b, 5000), (-0.25, 0.25, 0.0)[i]), t0, 0.8))
    n = N(2.2)
    pad = (osc(261.63, n) + 0.5 * osc(130.81, n)) * env_asr(n, 0.25, 1.5) * 0.18
    layers.append((st(pad), 0.4, 1.0))
    return reverb(mix(*layers), rng, 1.6, 0.3, lo=200, hi=5000), 0.0, "onset"


@sfx("hit_soft_thud_01", "軟墊輕擊", ["hit", "thud", "soft", "accent", "short"], 1907)
def _(rng):
    ns = N(0.1)
    m = mix((thump(120, 70, 0.05), 0, 1.0), (lp(noise(rng, ns), 400) * env_perc(ns, 0.0005, 0.03), 0, 0.5),
            (click(rng, 300, 1500, 0.0015, 0.008), 0, 0.35))[:, 0]
    return reverb(widen(m, rng, 0.15), rng, 0.25, 0.12, lo=100, hi=2500), 0.0, "onset"


# ----------------------------------------------------------------------------
# ambience (loop-periodic synthesis: every component has an integer number of
# cycles per loop, noise is shaped in the FFT domain, events wrap around)
# ----------------------------------------------------------------------------
def st_noise(rng, n, shape, width=0.6):
    m, a, b = (circ_noise(rng, n, shape) for _ in range(3))
    return np.stack([np.sqrt(1 - width) * m + np.sqrt(width) * a, np.sqrt(1 - width) * m + np.sqrt(width) * b], axis=1)


def lfo(rng, n, cycles, depth, T):
    """slow loop-periodic modulation around 1.0 (sum of integer-cycle sines)"""
    t = tt(n)
    y = np.zeros(n)
    for c in cycles:
        y += np.sin(TAU * c * t / T + rng.uniform(0, TAU))
    return 1.0 + depth * y / len(cycles)


def snap(f, T):
    return round(f * T) / T


def tones(rng, n, T, specs, mod_depth=0.15):
    """specs: (freq, gain). Each partial gets independent slow AM + stereo phase."""
    t = tt(n)
    out = np.zeros((n, 2))
    for f, g in specs:
        fs = snap(f, T)
        ph = rng.uniform(0, TAU)
        for ch in (0, 1):
            am = lfo(rng, n, rng.integers(1, 6, 2), mod_depth, T)
            out[:, ch] += g * am * np.sin(TAU * fs * t + ph + ch * rng.uniform(-0.6, 0.6))
    return out


@amb("amb_server_room", "機房（風扇氣流＋微弱硬碟聲）", ["ambience", "server", "fan", "hum", "datacenter"], 5101, 16.0)
def _(rng):
    T = 16.0
    n = N(T)
    x = st_noise(rng, n, band_shape(90, 700, tilt=-3.0), 0.6)
    x[:, 0] *= lfo(rng, n, (3, 7), 0.12, T)
    x[:, 1] *= lfo(rng, n, (4, 9), 0.12, T)
    x += st_noise(rng, n, band_shape(1500, 6000, tilt=-4.0), 0.8) * 0.13
    x += tones(rng, n, T, [(118.5, 0.11), (121.25, 0.09), (237.0, 0.05), (242.5, 0.04), (355.5, 0.02), (480.0, 0.012)])
    ch = np.zeros((n, 2))
    for c0 in rng.integers(0, n, 26):
        pos, p = int(c0), rng.uniform(-0.6, 0.6)
        for _k in range(int(rng.integers(4, 11))):
            tk = click(rng, 900, 3200, 0.0015, 0.01) * 0.6 + 0.4 * modal([rng.uniform(1100, 1700)], [0.003], [1.0], 0.01, np.pi / 2)
            add_circ(ch, pan(tk, p), pos, rng.uniform(0.25, 0.6))
            pos += int(rng.integers(N(0.025), N(0.07)))
    x += circ_reverb(ch, rng, 0.5, 0.3) * 6.0
    return x


@amb("amb_lab_hum", "實驗室（乾淨電流哼聲＋柔和空氣）", ["ambience", "lab", "hum", "electrical", "clean"], 5102, 14.0)
def _(rng):
    T = 14.0
    n = N(T)
    t = tt(n)
    x = tones(rng, n, T, [(60, 0.45), (120, 0.32), (180, 0.16), (240, 0.07), (300, 0.045), (420, 0.02)], 0.06)
    x += st_noise(rng, n, band_shape(150, 2500, tilt=-4.5), 0.7) * 0.36
    buzz = st_noise(rng, n, band_shape(3000, 8000), 0.8) * (np.abs(np.sin(TAU * 60 * t)) ** 4)[:, None]
    x += buzz * 0.03
    x[:, 0] *= lfo(rng, n, (2, 5), 0.06, T)
    x[:, 1] *= lfo(rng, n, (3, 4), 0.06, T)
    return x


@amb("amb_inside_chip", "晶片內部（微電流、細碎火花、高頻微光、低頻脈動）", ["ambience", "chip", "micro", "electric", "shimmer"], 5103, 12.0)
def _(rng):
    T = 12.0
    n = N(T)
    t = tt(n)
    pulse = (0.5 + 0.5 * np.sin(TAU * 24 * t / T)) ** 2
    x = st((np.sin(TAU * 55 * t) * 0.3 + np.sin(TAU * 110 * t + 0.7) * 0.22 + np.sin(TAU * 165 * t + 1.9) * 0.08)
           * (0.35 + 0.65 * pulse))
    bz = harm(90.0, n, [1.0 / k for k in range(1, 9)])
    x += st(circ_eq(bz, band_shape(0, 800))) * 0.1 * lfo(rng, n, (2, 5), 0.3, T)[:, None]
    sh = np.zeros((n, 2))
    for f in rng.uniform(4000, 10000, 14):
        fs = snap(f, T)
        am = (0.5 + 0.5 * np.sin(TAU * int(rng.integers(5, 40)) * t / T + rng.uniform(0, TAU))) ** 3
        sh += pan(np.sin(TAU * fs * t + rng.uniform(0, TAU)) * am, rng.uniform(-0.9, 0.9)) * 0.016 * (5000 / f)
    x += sh
    cr = np.zeros((n, 2))
    for pos in rng.integers(0, n, 520):
        add_circ(cr, pan(click(rng, 3000, 9000, 0.0003, 0.004), rng.uniform(-1, 1)), int(pos), 10 ** rng.uniform(-2.0, -1.2))
    x += circ_reverb(cr, rng, 0.25, 0.3, lo=1500, hi=9000)
    wash = st_noise(rng, n, band_shape(700, 2500), 0.8) * (1.0 + 0.3 * np.sin(TAU * 96 * t / T))[:, None]
    x += wash * 0.06
    return x


@amb("amb_retro_room", "復古房間（極低 CRT 高頻＋磁帶嘶聲＋柔和室內）", ["ambience", "retro", "crt", "tape", "hiss", "room"], 5104, 15.0)
def _(rng):
    T = 15.0
    n = N(T)
    t = tt(n)
    x = st_noise(rng, n, band_shape(40, 350, tilt=-4.0), 0.4) * 0.5
    hiss = st_noise(rng, n, band_shape(1500, 7500, 2, 3, tilt=-1.5), 0.9) * 0.065
    hiss[:, 0] *= lfo(rng, n, (5, 11, 23), 0.14, T)
    hiss[:, 1] *= lfo(rng, n, (6, 13, 19), 0.14, T)
    x += hiss
    x += tones(rng, n, T, [(60, 0.08), (120, 0.05), (180, 0.02)], 0.08)
    fb = circ_eq(harm(60.0, n, [1.0 / k for k in range(1, 40)]), band_shape(300, 2500))
    x += st(fb) * 0.02
    crt = np.sin(TAU * snap(15734.0, T) * t) * lfo(rng, n, (2, 7), 0.25, T) * 0.004
    x += pan(crt, 0.3)
    return x


@amb("amb_space_void", "太空虛空（深沉緩慢低鳴＋空靈氣流）", ["ambience", "space", "void", "drone", "airy"], 5105, 20.0)
def _(rng):
    T = 20.0
    n = N(T)
    t = tt(n)
    x = tones(rng, n, T, [(40.0, 0.3), (60.1, 0.32), (80.15, 0.26), (120.2, 0.16)], 0.3)
    x += tones(rng, n, T, [(180.3, 0.06), (240.25, 0.05), (301.0, 0.04), (360.6, 0.025)], 0.6)
    a = st_noise(rng, n, band_shape(300, 900, tilt=-3.0), 0.8)
    b = st_noise(rng, n, band_shape(1200, 4000, tilt=-5.0), 0.9)
    wa = 0.5 + 0.5 * np.sin(TAU * 1 * t / T + rng.uniform(0, TAU))
    wb = 0.5 + 0.5 * np.sin(TAU * 2 * t / T + rng.uniform(0, TAU))
    x += a * (0.12 + 0.2 * wa)[:, None] + b * (0.05 + 0.12 * wb)[:, None]
    x += st_noise(rng, n, band_shape(5000, 11000), 0.9) * (0.02 * lfo(rng, n, (3,), 0.5, T))[:, None]
    return x


# ----------------------------------------------------------------------------
# finishing
# ----------------------------------------------------------------------------
def _tame_gain(f):
    b, a = C.peq_ba(3300.0, -3.5, 0.8)
    from scipy.signal import freqz
    return np.abs(freqz(b, a, worN=np.maximum(f, 1e-6), fs=SR)[1])


def finish(x, fade, fin):
    x = st(x)
    x = hp(x, 20.0)
    x = C.peq(x, 3300.0, -3.5, 0.8)  # tame the 2-5 kHz speech-presence band
    e = C.envelope(x, 5.0)
    idx = np.nonzero(e > np.max(e) * lin(-64.0))[0]
    x = x[: min(len(x), int(idx[-1]) + N(fade) + N(0.004))]
    if fin:
        x = fade_in(x, fin)
    x = fade_out(x, fade)
    return C.normalise_sfx(x)


def finish_loop(x):
    x = circ_eq(st(x), lambda f: _tame_gain(f) * band_shape(22.0, 30000.0)(f))
    n = len(x)
    p = np.mean(x ** 2, axis=1)
    k = N(0.02)
    w = np.ones(k) / k
    e = np.convolve(np.concatenate([p[-k:], p, p[:k]]), w, mode="same")[k:-k]
    x = np.roll(x, -int(np.argmin(e)), axis=0)  # put the seam in the quietest spot
    return C.normalise_sfx(x)


def code_sha():
    h = hashlib.sha256()
    for fn in ("gen_sfx.py", "sfx_core.py"):
        with open(os.path.join(HERE, fn), "rb") as f:
            h.update(f.read())
    return h.hexdigest()[:16]


def _license(id, seed):
    return {"type": "original", "spdx": "CC0-1.0", "author": AUTHOR,
            "proof": f"{SCRIPT_REL} --only {id} (seed {seed})"}


def _lufs_momentary(y, name):
    p = os.path.join(TMP, "tmp", name + "_lufs.wav")
    z = np.zeros((SR, 2))
    C.write_wav(p, np.concatenate([z, y, z]), "PCM_16")
    m = C.ebur128(p)["M_max"]
    os.remove(p)
    return None if (m is None or m < -70.0) else round(m, 1)


def render_sfx(id, sha):
    s = REG[id]
    rng = np.random.default_rng(s["seed"])
    x, hint, align = s["fn"](rng)
    if s["loop"]:
        x = finish_loop(x)
    else:
        x = finish(x, s["fade"], s["fin"])
    rel = f"sfx/{id}.flac"
    path = os.path.join(LIB, "sfx", id + ".flac")
    C.write_flac16(path, x)
    y = C.read_audio(path)  # everything below is measured on the file as shipped
    if s["loop"]:
        onset, align = 0.0, "onset"
    else:
        onset = C.measure_onset(y, hint, align)
    return {
        "id": id, "kind": "sfx", "category": s["category"], "title": s["title"], "file": rel,
        "seconds": round(len(y) / SR, 4), "samples": int(len(y)), "sampleRate": SR,
        "onsetMs": round(onset * 1000.0, 1), "align": align, "loop": bool(s["loop"]),
        "rmsDb": round(C.loudest_rms_db(y), 2), "peak": round(C.peak_db(y), 2), "lufs": _lufs_momentary(y, id),
        "tags": s["tags"],
        "generator": {"script": SCRIPT_REL, "seed": s["seed"], "sha": sha},
        "license": _license(id, s["seed"]),
    }


def _loop_lufs(loop, name):
    p = os.path.join(TMP, "tmp", name + "_x3.wav")
    C.write_wav(p, np.concatenate([loop, loop, loop]))
    r = C.ebur128(p)          # I (0.1 LU resolution), true peak
    r["I2"] = C.integrated_lufs(p)  # same measurement, 0.01 LU resolution (used to converge)
    os.remove(p)
    return r


def render_amb(id, sha):
    s = AMB[id]
    rng = np.random.default_rng(s["seed"])
    loop = s["fn"](rng)
    n = N(s["seconds"])
    assert loop.shape == (n, 2), loop.shape
    loop = circ_eq(loop, lambda f: band_shape(25.0, 30000.0)(f) * _tame_gain(f) ** 0.6)
    loop *= 0.1 / np.sqrt(np.mean(loop ** 2))
    wav = os.path.join(TMP, "amb", id + "_padded.wav")
    m4a = os.path.join(LIB, "ambience", id + ".m4a")
    info = {}
    for _pass in range(8):  # converge on -20.0 LUFS measured on the *decoded* loop
        src = _loop_lufs(loop, id)
        if _pass == 0:
            loop *= lin(-20.0 - src["I2"])
        padded = np.concatenate([loop[-PAD:], loop, loop[:PAD]])
        C.write_wav(wav, padded)
        C.encode_m4a(wav, m4a)
        dec = C.decode_s16(m4a)
        lag, corr = C.find_offset(padded, dec)
        trimmed = dec[PAD:PAD + n]
        r = _loop_lufs(trimmed, id + "_dec")
        info = {"lag": lag, "corr": round(corr, 5), "decoded_samples": int(len(dec)), "lufs": r["I"], "tp": r["tp"],
                "seam_src": C.seam_report(loop), "seam_dec": C.seam_report(trimmed)}
        info["lufs_precise"] = r["I2"]
        if r["I"] == -20.0:  # ffmpeg ebur128 (0.1 LU read-out) is the reference meter
            break
        d2, d1 = -20.0 - r["I2"], -20.0 - r["I"]
        loop *= lin(d2 if abs(d2) > 0.03 else 0.6 * d1)
    if info["lag"] != 0:
        raise RuntimeError(f"{id}: AAC decode offset {info['lag']} samples (must be 0)")
    if info["decoded_samples"] < PAD + n:
        raise RuntimeError(f"{id}: decoded too short")
    item = {
        "id": id, "kind": "ambience", "title": s["title"], "file": f"ambience/{id}.m4a",
        "seconds": round(n / SR, 4), "samples": n, "padSamples": PAD, "sampleRate": SR, "loop": True,
        "lufs": round(info["lufs"], 1), "truePeak": round(info["tp"], 1), "tags": s["tags"],
        "generator": {"script": SCRIPT_REL, "seed": s["seed"], "sha": sha},
        "license": _license(id, s["seed"]),
    }
    return item, info


# ----------------------------------------------------------------------------
# verification (reads only what is on disk + the manifest)
# ----------------------------------------------------------------------------
def verify():
    import soundfile as sf
    man = json.load(open(PART, encoding="utf-8"))["items"]
    problems, rows, total = [], [], 0
    dev_perc, dev_other = [], []
    cats: dict[str, list] = {}
    for it in man:
        path = os.path.join(LIB, it["file"])
        total += os.path.getsize(path)
        if it["kind"] != "sfx":
            continue
        inf = sf.info(path)
        y = C.read_audio(path)
        id = it["id"]

        def bad(msg):
            problems.append(f"{id}: {msg}")
        if (inf.samplerate, inf.channels, inf.subtype, inf.format) != (48000, 2, "PCM_16", "FLAC"):
            bad(f"format {inf.samplerate}/{inf.channels}/{inf.subtype}/{inf.format}")
        if len(y) != it["samples"] or abs(len(y) / SR - it["seconds"]) > 1e-4:
            bad("duration mismatch")
        rms, pk = C.loudest_rms_db(y), C.peak_db(y)
        if abs(rms - it["rmsDb"]) > 0.02 or abs(pk - it["peak"]) > 0.02:
            bad(f"level mismatch rms {rms:.2f} pk {pk:.2f}")
        if rms > -11.95 or pk > -0.99:
            bad(f"too loud rms {rms:.2f} pk {pk:.2f}")
        if not (abs(rms + 12.0) < 0.06 or abs(pk + 1.0) < 0.06):
            bad(f"not normalised rms {rms:.2f} pk {pk:.2f}")
        if np.max(np.abs(y)) >= 32767 / 32768:
            bad("clipping")
        dc = float(np.max(np.abs(np.mean(y, axis=0))))
        if dc > 2e-3:
            bad(f"DC {dc:.4f}")
        row = {"id": id, "rms": round(rms, 2), "peak": round(pk, 2), "dc": round(dc, 5),
               "first": round(float(np.max(np.abs(y[0]))), 4)}
        if it["loop"]:
            row["seam"] = C.seam_report(y)
            if row["seam"]["jump_ratio"] > 1.0 or row["seam"]["hf_ratio_max"] > 1.0:
                bad(f"loop seam {row['seam']}")
        else:
            if np.any(y[-1] != 0.0):
                bad("last sample not zero")
            al = it["align"]
            on = it["onsetMs"] / 1000.0
            loc = C.detect_onset_independent(y, al, near=on if al != "peak" else None)
            glob = C.detect_onset_independent(y, al)
            row["dev_ms"] = round((loc - on) * 1000.0, 2)
            row["dev_global_ms"] = round((glob - on) * 1000.0, 2)
            (dev_perc if al == "onset" else dev_other).append((abs(row["dev_ms"]), id))
            if al == "onset" and abs(row["dev_ms"]) > 2.0:
                bad(f"onset deviation {row['dev_ms']} ms")
            if al == "onset" and row["first"] > 0.05 and on > 0.003:
                bad("starts with a click")
        rows.append(row)
        cats.setdefault(it["category"], []).append((id, y))
    # variants must differ (max |normalised cross-correlation| over +-5 ms lags, per category)
    sim = {}
    for cat, lst in cats.items():
        worst = (0.0, "", "")
        for i in range(len(lst)):
            for j in range(i + 1, len(lst)):
                a, b = np.mean(lst[i][1], axis=1), np.mean(lst[j][1], axis=1)
                n = max(len(a), len(b))
                a, b = np.pad(a, (0, n - len(a))), np.pad(b, (0, n - len(b)))
                from scipy.signal import fftconvolve
                c = fftconvolve(a, b[::-1])[n - 1 - 240: n + 240]
                v = float(np.max(np.abs(c)) / (np.sqrt(np.sum(a ** 2) * np.sum(b ** 2)) + 1e-20))
                if v > worst[0]:
                    worst = (round(v, 3), lst[i][0], lst[j][0])
        sim[cat] = worst
        if worst[0] > 0.8:
            problems.append(f"{cat}: variants too similar {worst}")
    # ambience
    amb_rows = []
    for it in man:
        if it["kind"] != "ambience":
            continue
        id = it["id"]
        path = os.path.join(LIB, it["file"])
        dec = C.decode_s16(path)
        n, P = it["samples"], it["padSamples"]
        loop = dec[P:P + n]
        r = _loop_lufs(loop, id + "_verify")
        row = {"id": id, "decoded": len(dec), "expected": n + 2 * P, "lufs": r["I"], "tp": r["tp"],
               "seam": C.seam_report(loop), "dc": round(float(np.max(np.abs(np.mean(loop, axis=0)))), 5),
               "bytes": os.path.getsize(path)}
        src = os.path.join(TMP, "amb", id + "_padded.wav")
        if os.path.exists(src):
            ref = C.read_audio(src)
            row["lag"], row["corr"] = C.find_offset(ref, dec, seconds=len(ref) / SR)
            row["corr"] = round(row["corr"], 5)
            # pad continuity: decoded pre/post pad must equal the loop's tail/head (the codec saw a continuous loop)
            row["residual_db"] = round(C.db(np.sqrt(np.mean((dec[:len(ref)] - ref[:len(dec)]) ** 2)) /
                                            np.sqrt(np.mean(ref ** 2))), 1)
            if row["lag"] != 0:
                problems.append(f"{id}: decode offset {row['lag']}")
        if len(dec) < n + P:
            problems.append(f"{id}: decoded too short")
        if abs(r["I"] + 20.0) > 0.1 or abs(r["I"] - it["lufs"]) > 0.1:
            problems.append(f"{id}: LUFS {r['I']}")
        if row["seam"]["jump_ratio"] > 1.0 or row["seam"]["hf_ratio_max"] > 1.0:
            problems.append(f"{id}: loop seam {row['seam']}")
        amb_rows.append(row)
    out = {"files": len(man), "total_bytes": total, "total_mb": round(total / 1048576, 3),
           "onset_dev_max_percussive_ms": max(dev_perc) if dev_perc else None,
           "onset_dev_max_peak_end_ms": max(dev_other) if dev_other else None,
           "similarity_worst_per_category": sim, "sfx": rows, "ambience": amb_rows, "problems": problems}
    if total > 12 * 1048576:
        problems.append("library exceeds 12 MB")
    json.dump(out, open(os.path.join(TMP, "verify.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(json.dumps({k: v for k, v in out.items() if k not in ("sfx",)}, ensure_ascii=False, indent=1))
    glob_diff = [(r["id"], r["dev_global_ms"]) for r in rows if "dev_global_ms" in r and abs(r["dev_global_ms"]) > 5]
    print("global detector lands elsewhere (pre-roll / multi-event or peak/end aligned):", glob_diff)
    print("PROBLEMS:" if problems else "VERIFY OK", *problems, sep="\n  ")
    return 1 if problems else 0


def pngs():
    """one spectrogram + waveform strip per category (all variants, 0.15 s gaps) and per ambience"""
    man = json.load(open(PART, encoding="utf-8"))["items"]
    out = os.path.join(TMP, "png")
    os.makedirs(out, exist_ok=True)
    groups: dict[str, list] = {}
    for it in man:
        if it["kind"] == "sfx":
            groups.setdefault(it["category"], []).append(it)
    jobs = []
    for cat, items in groups.items():
        parts = []
        for it in items:
            parts += [C.read_audio(os.path.join(LIB, it["file"])), np.zeros((N(0.15), 2))]
        w = os.path.join(TMP, "tmp", f"sheet_{cat}.wav")
        C.write_wav(w, np.concatenate(parts), "PCM_16")
        jobs.append((w, cat))
        print(cat, [(it["id"], it["seconds"]) for it in items])
    for it in man:
        if it["kind"] == "ambience":
            dec = C.decode_s16(os.path.join(LIB, it["file"]))
            lp_ = dec[it["padSamples"]: it["padSamples"] + it["samples"]]
            w = os.path.join(TMP, "tmp", f"sheet_{it['id']}.wav")
            # last 4 s + first 4 s: the loop seam sits exactly in the middle of the picture
            C.write_wav(w, np.concatenate([lp_[-4 * SR:], lp_[:4 * SR]]) * lin(8.0), "PCM_16")
            jobs.append((w, it["id"]))
    for w, name in jobs:
        for kind, flt in (("spec", "showspectrumpic=s=1200x400:legend=0"),
                          ("wave", "showwavespic=s=1200x200:split_channels=1")):
            subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", w, "-lavfi", flt,
                            os.path.join(out, f"{name}_{kind}.png")], check=True)
    print("png ->", out)


def main():
    for _s in (sys.stdout, sys.stderr):
        if hasattr(_s, "reconfigure"):
            _s.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--only", default="", help="comma separated ids")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--verify", action="store_true")
    ap.add_argument("--png", action="store_true")
    a = ap.parse_args()
    ids = list(REG) + list(AMB)
    if a.list:
        for i in ids:
            s = REG.get(i) or AMB[i]
            print(f"{i:32s} seed {s['seed']}  {s['title']}")
        return 0
    if a.verify:
        return verify()
    if a.png:
        pngs()
        return 0
    only = [s.strip() for s in a.only.split(",") if s.strip()]
    unknown = [i for i in only if i not in ids]
    if unknown:
        print("unknown ids:", unknown)
        return 2
    os.makedirs(os.path.join(TMP, "tmp"), exist_ok=True)
    sha = code_sha()
    existing = {}
    if only and os.path.exists(PART):
        existing = {it["id"]: it for it in json.load(open(PART, encoding="utf-8"))["items"]}
    for i in (only or ids):
        if i in REG:
            it = render_sfx(i, sha)
            print(f"{i:32s} {it['seconds']:6.3f}s onset {it['onsetMs']:7.1f} {it['align']:5s} "
                  f"rms {it['rmsDb']:6.2f} pk {it['peak']:6.2f} lufs {it['lufs']}")
        else:
            it, info = render_amb(i, sha)
            print(f"{i:32s} {it['seconds']:6.3f}s lufs {it['lufs']} tp {it['truePeak']} {info}")
        existing[i] = it
    items = [existing[i] for i in ids if i in existing]
    os.makedirs(os.path.dirname(PART), exist_ok=True)
    with open(PART, "w", encoding="utf-8") as f:
        json.dump({"items": items}, f, ensure_ascii=False, indent=1)
        f.write("\n")
    total = sum(os.path.getsize(os.path.join(LIB, it["file"])) for it in items)
    print(f"{len(items)} items, {total / 1048576:.2f} MB -> {PART}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
