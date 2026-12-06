"""sfx_core.py - DSP + measurement helpers for gen_sfx.py (Pikara Science Studio).

Pure numpy/scipy synthesis building blocks. Everything is deterministic: all
randomness comes from numpy Generators handed in by the caller.
Stereo buffers are float64 arrays of shape (n, 2) at 48 kHz.
"""
from __future__ import annotations

import os
import re
import subprocess

import numpy as np
import soundfile as sf
from scipy import signal as sg

SR = 48000
TAU = 2.0 * np.pi


# ----------------------------------------------------------------------------
# basics
# ----------------------------------------------------------------------------
def N(sec: float) -> int:
    return int(round(sec * SR))


def tt(n: int) -> np.ndarray:
    return np.arange(n) / SR


def db(x: float) -> float:
    return 20.0 * np.log10(max(float(x), 1e-12))


def lin(d: float) -> float:
    return 10.0 ** (d / 20.0)


def st(m) -> np.ndarray:
    """mono -> stereo (n,2)"""
    m = np.asarray(m, dtype=np.float64)
    return m if m.ndim == 2 else np.stack([m, m], axis=1)


def phase_of(freq, n=None):
    if np.isscalar(freq):
        return TAU * float(freq) * tt(n)
    freq = np.asarray(freq, dtype=np.float64)
    ph = TAU * np.cumsum(freq) / SR
    return ph - ph[0]


def osc(freq, n=None, shape="sin", phase=0.0):
    """Oscillator. freq scalar (needs n) or per-sample array."""
    ph = phase_of(freq, n) + phase
    if shape == "sin":
        return np.sin(ph)
    # band-limited additive shapes (odd harmonics below 14 kHz only -> no aliasing)
    f = np.full(len(ph), float(freq)) if np.isscalar(freq) else np.asarray(freq, dtype=np.float64)
    out = np.zeros(len(ph))
    for k in range(1, 40, 2):
        if np.min(f) * k >= 14000.0:
            break
        if shape == "tri":
            a = (8.0 / np.pi ** 2) * (-1) ** ((k - 1) // 2) / k ** 2
        elif shape == "sq":  # soft square: 1/k with an extra roll-off above the 9th harmonic
            a = (4.0 / np.pi) / k / (1.0 + (k / 9.0) ** 2) * 0.85
        else:
            raise ValueError(shape)
        out += a * np.sin(k * ph) * (k * f < 14000.0)
    return out


def harm(freq, n=None, amps=(1.0,), fmax=14000.0):
    """Band-limited additive oscillator: sum amps[k-1] * sin(k * phase)."""
    ph = phase_of(freq, n)
    f = np.full(len(ph), float(freq)) if np.isscalar(freq) else np.asarray(freq)
    out = np.zeros(len(ph))
    for k, a in enumerate(amps, start=1):
        if a == 0.0:
            continue
        mask = (k * f) < fmax
        out += a * np.sin(k * ph) * mask
    return out


def saw(freq, n=None, nh=30, tilt=1.0):
    return harm(freq, n, [((-1) ** (k + 1)) / (k ** tilt) for k in range(1, nh + 1)]) * (2 / np.pi)


def glide(f0, f1, n, curve="exp"):
    x = np.linspace(0.0, 1.0, n)
    if curve == "exp":
        return f0 * (f1 / f0) ** x
    if curve == "lin":
        return f0 + (f1 - f0) * x
    if curve == "fast":  # quick start, settles
        return f1 + (f0 - f1) * np.exp(-5.0 * x)
    if curve == "late":  # slow start, accelerates
        return f0 * (f1 / f0) ** (x ** 2.2)
    raise ValueError(curve)


# ----------------------------------------------------------------------------
# envelopes
# ----------------------------------------------------------------------------
def end_taper(n, frac=0.12, max_sec=0.03):
    """1 ... 0 raised-cosine over the last part of a layer, so that a truncated
    exponential decay never ends on a step (= no micro-click at the layer end)."""
    e = np.ones(n)
    k = max(2, min(int(n * frac), N(max_sec)))
    e[n - k:] = 0.5 + 0.5 * np.cos(np.pi * (np.arange(k) + 1) / k)
    return e


def env_perc(n, attack=0.001, tau=0.05):
    t = tt(n)
    a = np.clip(t / attack, 0.0, 1.0) if attack > 0 else np.ones(n)
    return a * np.exp(-np.maximum(t - attack, 0.0) / tau) * end_taper(n)


def env_seg(points, n):
    """piecewise-linear envelope from [(sec, value), ...]"""
    ts, vs = zip(*points)
    return np.interp(tt(n), ts, vs)


def env_gauss(n, center, width):
    t = tt(n)
    return np.exp(-0.5 * ((t - center) / width) ** 2)


def env_asr(n, a, r):
    """raised-cosine attack / release, flat sustain"""
    e = np.ones(n)
    na, nr = min(N(a), n), min(N(r), n)
    if na > 0:
        e[:na] *= 0.5 - 0.5 * np.cos(np.pi * np.arange(na) / na)
    if nr > 0:
        e[n - nr:] *= 0.5 + 0.5 * np.cos(np.pi * (np.arange(nr) + 1) / nr)
    return e


def fade_out(x, sec):
    x = np.array(x, dtype=np.float64, copy=True)
    k = min(N(sec), len(x))
    if k > 1:
        ramp = 0.5 + 0.5 * np.cos(np.pi * np.arange(k) / (k - 1))
        x[len(x) - k:] *= ramp[:, None] if x.ndim == 2 else ramp
    x[-1] = 0.0
    return x


def fade_in(x, sec):
    x = np.array(x, dtype=np.float64, copy=True)
    k = min(N(sec), len(x))
    if k > 1:
        ramp = 0.5 - 0.5 * np.cos(np.pi * np.arange(k) / k)
        x[:k] *= ramp[:, None] if x.ndim == 2 else ramp
    return x


# ----------------------------------------------------------------------------
# noise
# ----------------------------------------------------------------------------
def noise(rng, n, color="white"):
    w = rng.standard_normal(n)
    if color == "white":
        return w
    X = np.fft.rfft(w)
    f = np.fft.rfftfreq(n, 1.0 / SR)
    f[0] = f[1] if n > 1 else 1.0
    if color == "pink":
        X *= 1.0 / np.sqrt(f / 1000.0)
    elif color == "brown":
        X *= 1.0 / (f / 1000.0)
    X[f < 20.0] = 0.0
    y = np.fft.irfft(X, n)
    return y / (np.std(y) + 1e-12)


def circ_noise(rng, n, shape):
    """Loop-periodic noise with magnitude response shape(f_hz) -> gain (unit RMS)."""
    X = np.fft.rfft(rng.standard_normal(n))
    f = np.fft.rfftfreq(n, 1.0 / SR)
    X *= shape(f)
    X[0] = 0.0
    y = np.fft.irfft(X, n)
    return y / (np.std(y) + 1e-12)


def band_shape(lo, hi, slope_lo=2.0, slope_hi=2.0, tilt=0.0):
    """smooth band-pass magnitude (Butterworth-like skirts) with optional dB/oct tilt"""
    def fn(f):
        f = np.maximum(f, 1e-3)
        g = 1.0 / np.sqrt(1.0 + (lo / f) ** (2 * slope_lo)) if lo > 0 else np.ones_like(f)
        g = g / np.sqrt(1.0 + (f / hi) ** (2 * slope_hi))
        if tilt:
            g = g * (f / 1000.0) ** (tilt / 6.0206)
        return g
    return fn


# ----------------------------------------------------------------------------
# filters
# ----------------------------------------------------------------------------
def _sos(kind, fc, order):
    return sg.butter(order, np.asarray(fc) / (SR / 2), btype=kind, output="sos")


def lp(x, fc, order=2):
    return sg.sosfilt(_sos("low", min(fc, SR * 0.45), order), x, axis=0)


def hp(x, fc, order=2):
    return sg.sosfilt(_sos("high", fc, order), x, axis=0)


def bp(x, lo, hi, order=2):
    return sg.sosfilt(_sos("band", [lo, min(hi, SR * 0.45)], order), x, axis=0)


def peq_ba(f0, gain_db, q):
    A = 10 ** (gain_db / 40.0)
    w0 = TAU * f0 / SR
    al = np.sin(w0) / (2 * q)
    b = np.array([1 + al * A, -2 * np.cos(w0), 1 - al * A])
    a = np.array([1 + al / A, -2 * np.cos(w0), 1 - al / A])
    return b / a[0], a / a[0]


def peq(x, f0, gain_db, q=1.0):
    b, a = peq_ba(f0, gain_db, q)
    return sg.lfilter(b, a, x, axis=0)


def svf(x, fc, q=1.0, mode="bp"):
    """Time-varying TPT state-variable filter (mono). fc: scalar or array (Hz)."""
    n = len(x)
    fc = np.clip(np.broadcast_to(np.asarray(fc, dtype=np.float64), (n,)), 15.0, SR * 0.45)
    qq = np.broadcast_to(np.asarray(q, dtype=np.float64), (n,))
    g = np.tan(np.pi * fc / SR)
    k = 1.0 / qq
    a1 = 1.0 / (1.0 + g * (g + k))
    a2 = g * a1
    a3 = g * a2
    A1, A2, A3, K, X = a1.tolist(), a2.tolist(), a3.tolist(), k.tolist(), np.asarray(x, dtype=np.float64).tolist()
    out = [0.0] * n
    ic1 = ic2 = 0.0
    m = {"lp": 0, "bp": 1, "hp": 2}[mode]
    for i in range(n):
        v3 = X[i] - ic2
        v1 = A1[i] * ic1 + A2[i] * v3
        v2 = ic2 + A2[i] * ic1 + A3[i] * v3
        ic1 = 2.0 * v1 - ic1
        ic2 = 2.0 * v2 - ic2
        if m == 0:
            out[i] = v2
        elif m == 1:
            out[i] = v1 * K[i]  # unity gain at centre
        else:
            out[i] = X[i] - K[i] * v1 - v2
    return np.array(out)


def circ_eq(x, gain_fn):
    """zero-phase, loop-periodic EQ: multiply spectrum by gain_fn(f)."""
    X = np.fft.rfft(x, axis=0)
    f = np.fft.rfftfreq(len(x), 1.0 / SR)
    g = gain_fn(f)
    X *= g[:, None] if x.ndim == 2 else g
    return np.fft.irfft(X, len(x), axis=0)


def softclip(x, drive=1.0):
    return np.tanh(x * drive) / np.tanh(drive)


# ----------------------------------------------------------------------------
# stereo / space
# ----------------------------------------------------------------------------
def pan(m, p):
    """equal-power pan, p in [-1,1] (scalar or array)"""
    th = (np.asarray(p) + 1.0) * np.pi / 4.0
    return np.stack([m * np.cos(th), m * np.sin(th)], axis=1) * np.sqrt(2.0) * 0.7071


def widen(m, rng, amount=0.35, ms=12.0):
    """mono -> stereo via a decorrelated side signal (mono-compatible: L+R = 2*mid)."""
    k = N(ms / 1000.0)
    h = rng.standard_normal(k) * np.exp(-np.arange(k) / (k / 4.0))
    h[: N(0.001)] = 0.0  # keep the side signal off the transient
    h /= np.sqrt(np.sum(h ** 2)) + 1e-12
    s = sg.fftconvolve(m, h)[: len(m)] * amount
    return np.stack([m + s, m - s], axis=1)


def make_ir(rng, t60=0.6, lo=250.0, hi=6000.0, predelay=0.008, damp=0.5):
    """synthetic stereo room IR: decaying band-limited noise, HF decays faster."""
    n = N(t60 * 1.25)
    t = tt(n)
    raw = rng.standard_normal((n, 2))
    low = bp(raw, lo, max(lo * 2.5, hi * 0.3)) * np.exp(-6.91 * t / t60)[:, None]
    high = bp(raw, max(lo * 2.5, hi * 0.3), hi) * np.exp(-6.91 * t / (t60 * damp))[:, None]
    ir = low + high
    ir[: N(0.002)] *= np.linspace(0, 1, N(0.002))[:, None]
    ir = fade_out(ir, min(0.05, t60 * 0.3))
    ir /= np.sqrt(np.sum(ir ** 2, axis=0, keepdims=True)) + 1e-12
    return np.concatenate([np.zeros((N(predelay), 2)), ir])


def reverb(x, rng, t60=0.6, mix=0.25, lo=250.0, hi=6000.0, predelay=0.008, damp=0.5):
    """adds a wet tail (output is longer than the input). Dry signal is untouched."""
    x = st(x)
    ir = make_ir(rng, t60, lo, hi, predelay, damp)
    wet = np.stack([sg.fftconvolve(x[:, c], ir[:, c]) for c in (0, 1)], axis=1)
    out = np.zeros_like(wet)
    out[: len(x)] = x
    return out + mix * wet


def circ_reverb(x, rng, t60=0.6, mix=0.25, lo=250.0, hi=6000.0, predelay=0.008, damp=0.5):
    """loop-periodic reverb (wraps the tail around)."""
    x = st(x)
    n = len(x)
    ir = make_ir(rng, t60, lo, hi, predelay, damp)
    fold = np.zeros((n, 2))
    for i in range(0, len(ir), n):
        seg = ir[i:i + n]
        fold[: len(seg)] += seg
    wet = np.fft.irfft(np.fft.rfft(x, axis=0) * np.fft.rfft(fold, axis=0), n, axis=0)
    return x + mix * wet


def echo(x, time=0.12, fb=0.4, mix=0.3, taps=4, lpf=3500.0, ping=True):
    x = st(x)
    d = N(time)
    out = np.zeros((len(x) + d * taps, 2))
    out[: len(x)] = x
    cur = x
    g = mix
    for i in range(1, taps + 1):
        cur = lp(cur, lpf)
        if ping:
            cur = cur[:, ::-1]
        out[d * i: d * i + len(x)] += g * cur
        g *= fb
    return out


class Buf:
    """growable stereo mix buffer"""

    def __init__(self, sec=0.0):
        self.a = np.zeros((N(sec), 2))

    def add(self, x, at=0.0, gain=1.0):
        x = st(x)
        i = N(at)
        end = i + len(x)
        if end > len(self.a):
            self.a = np.concatenate([self.a, np.zeros((end - len(self.a), 2))])
        self.a[i:end] += gain * x
        return self


def add_circ(buf, x, idx, gain=1.0):
    """add x into loop buffer at sample idx with wrap-around"""
    x = st(x)
    n = len(buf)
    pos = (idx + np.arange(len(x))) % n
    np.add.at(buf, (pos, 0), gain * x[:, 0])
    np.add.at(buf, (pos, 1), gain * x[:, 1])


# ----------------------------------------------------------------------------
# sound primitives
# ----------------------------------------------------------------------------
def click(rng, lo=1200.0, hi=7000.0, tau=0.0012, dur=0.02):
    """band-limited noise transient that starts at full level on sample 0"""
    n = N(dur)
    x = rng.standard_normal(n) * np.exp(-tt(n) / tau)
    y = bp(x, lo, hi, order=1)
    return y / (np.max(np.abs(y)) + 1e-12)


def modal(freqs, taus, amps, dur, phase=0.0):
    """sum of exponentially decaying partials"""
    n = N(dur)
    t = tt(n)
    out = np.zeros(n)
    for f, tau, a in zip(freqs, taus, amps):
        out += a * np.exp(-t / tau) * np.sin(TAU * f * t + phase)
    return out * end_taper(n)


def bell(f, dur, tau=0.5, bright=0.5, warm=True):
    """warm additive bell; partial taus shorten with partial index"""
    ratios = (1.0, 2.0, 3.0, 4.16, 5.43, 6.8) if warm else (1.0, 2.76, 5.4, 8.93)
    amps = [bright ** k for k in range(len(ratios))]
    taus = [tau / (1.0 + 0.9 * k) for k in range(len(ratios))]
    keep = [(r, tu, a) for r, tu, a in zip(ratios, taus, amps) if f * r < 9000]
    r, tu, a = zip(*keep)
    y = modal([f * q for q in r], tu, a, dur)
    return y * np.clip(tt(len(y)) / 0.0015, 0, 1)


VOWELS = {  # F1, F2, F3 (Hz)
    "a": (850, 1250, 2600), "e": (520, 1750, 2500), "i": (320, 2100, 2900),
    "o": (520, 920, 2400), "u": (360, 760, 2300),
}


def _formant_gain(f, formants, bw):
    g = np.zeros_like(f)
    for (fc, a), b in zip(formants, bw):
        g += a / (1.0 + ((f - fc) / b) ** 2)
    return g


def voice(f0, vowel_a="a", vowel_b=None, shift=1.15, nh=24, breath=0.0, rng=None):
    """cute formant voice: additive harmonics weighted by (morphing) vowel formants.
    f0: per-sample array."""
    f0 = np.asarray(f0, dtype=np.float64)
    n = len(f0)
    ph = phase_of(f0)
    x = np.linspace(0.0, 1.0, n)
    fa = np.array(VOWELS[vowel_a]) * shift
    fb = np.array(VOWELS[vowel_b or vowel_a]) * shift
    amps = (1.0, 0.6, 0.22)
    bw = (170.0, 220.0, 300.0)
    out = np.zeros(n)
    for k in range(1, nh + 1):
        fk = k * f0
        if np.min(fk) > 9000:
            break
        g = np.zeros(n)
        for j in range(3):
            fc = fa[j] + (fb[j] - fa[j]) * x
            g += amps[j] / (1.0 + ((fk - fc) / bw[j]) ** 2)
        out += (g + 0.02) / k ** 0.5 * np.sin(k * ph) * (fk < 9000)
    if breath and rng is not None:
        out += breath * bp(rng.standard_normal(n), 1500, 5000) * np.max(np.abs(out))
    # level the syllable: the caller's envelope alone decides the loudness contour
    k = N(0.012) | 1
    lev = np.sqrt(np.convolve(np.pad(out ** 2, k // 2, mode="edge"), np.ones(k) / k, mode="valid"))
    out = out / (lev + 0.05 * np.max(lev))
    return out / (np.max(np.abs(out)) + 1e-12)


# ----------------------------------------------------------------------------
# measurement
# ----------------------------------------------------------------------------
def loudest_rms_db(x, win=0.1):
    """RMS (dBFS, over both channels) of the loudest `win` second window.
    Files shorter than the window are measured as if zero-padded to it."""
    p = np.mean(st(x) ** 2, axis=1)
    w = N(win)
    if len(p) < w:
        return 10.0 * np.log10(max(np.sum(p) / w, 1e-20))
    c = np.concatenate([[0.0], np.cumsum(p)])
    return 10.0 * np.log10(max(np.max(c[w:] - c[:-w]) / w, 1e-20))


def peak_db(x):
    return db(np.max(np.abs(x)))


def normalise_sfx(x, target_rms=-12.0, max_peak=-1.0):
    g = lin(target_rms - loudest_rms_db(x))
    pk = np.max(np.abs(x)) * g
    if pk > lin(max_peak):
        g *= lin(max_peak) / pk
    return x * g


def envelope(x, ms=1.0, window="box"):
    """centred short-time RMS envelope of the stereo sum of powers"""
    p = np.mean(st(x) ** 2, axis=1)
    k = max(1, N(ms / 1000.0)) | 1
    w = np.ones(k) if window == "box" else np.hanning(k + 2)[1:-1]
    w = w / np.sum(w)
    return np.sqrt(np.maximum(np.convolve(p, w, mode="same"), 0.0))


def measure_onset(x, hint, align):
    """Manifest onset (seconds), measured on the rendered audio.
    onset: first time the 1 ms envelope reaches 30 % of its local maximum
           (local = hint-20 ms .. hint+15 ms, i.e. the attack, not a later swelling body).
    peak : energy centroid of the top of the pass-by (the contiguous region around the
           maximum of an 80 ms Hann envelope that stays within 3 dB of it).
    end  : end of the build = last time the 5 ms envelope is within 3 dB of its max."""
    if align == "onset":
        e = envelope(x, 1.0)
        a = max(0, N(hint - 0.02))
        b = min(len(e), N(hint + 0.015))
        m = np.max(e[a:b])
        idx = a + int(np.argmax(e[a:b] >= 0.3 * m))
        return idx / SR
    if align == "peak":
        e = envelope(x, 80.0, "hann")
        i = j = int(np.argmax(e))
        thr = e[i] * lin(-3.0)
        while i > 0 and e[i - 1] >= thr:
            i -= 1
        while j + 1 < len(e) and e[j + 1] >= thr:
            j += 1
        w = e[i:j + 1] ** 2
        return float(np.sum(np.arange(i, j + 1) * w) / np.sum(w)) / SR
    if align == "end":
        e = envelope(x, 5.0)
        idx = np.nonzero(e >= lin(-3.0) * np.max(e))[0]
        return int(idx[-1]) / SR
    raise ValueError(align)


def detect_onset_independent(x, align, near=None, span=0.06):
    """Independent detector used for verification (different method from measure_onset).
    onset: high-frequency-content detector - the signal is high-passed at 700 Hz (removes
           the ripple of low bodies), smoothed with a 2 ms Hann window, and the first
           local maximum of the envelope derivative that reaches 40 % of the largest
           derivative in the search range is the onset (steepest point of the first rise).
    end  : falling edge = last time an 8 ms Hann envelope is above 25 % of its maximum.
    peak : centre of the loudest 100 ms box window."""
    if align == "peak":
        p = np.mean(st(x) ** 2, axis=1)
        w = min(N(0.1), len(p))
        c = np.concatenate([[0.0], np.cumsum(p)])
        return (int(np.argmax(c[w:] - c[:-w])) + w / 2) / SR
    if align == "end":
        e = envelope(x, 8.0, "hann")
        return int(np.nonzero(e >= 0.25 * np.max(e))[0][-1]) / SR
    y = sg.sosfilt(_sos("high", 700.0, 2), st(x), axis=0)
    d = np.diff(envelope(y, 2.0, "hann"))
    a, b = 0, len(d)
    if near is not None:
        a, b = max(0, N(near - span)), min(len(d), N(near + span))
    seg = d[a:b]
    thr = 0.4 * np.max(seg)
    i = int(np.argmax(seg >= thr))
    while i + 1 < len(seg) and seg[i + 1] >= seg[i]:
        i += 1
    return (a + i + 0.5) / SR


def seam_report(loop):
    """Loop seam quality. Returns dict with
    jump_ratio : |x[0]-x[-1]| / 99.9th percentile of |diff| inside the loop
    hf_ratio   : high-passed (>5 kHz) energy in 2 ms around the seam relative to the
                 max of the same measure at 400 interior positions (<=1 => no click)."""
    x = st(loop)
    n = len(x)
    d = np.abs(np.diff(x, axis=0))
    jump = float(np.max(np.abs(x[0] - x[-1])) / (np.percentile(d, 99.9) + 1e-12))
    k = N(0.02)
    w = N(0.001)
    sos = _sos("high", 5000.0, 4)

    def hf_at(center):
        idx = (center + np.arange(-k, k)) % n
        y = sg.sosfilt(sos, x[idx], axis=0)
        return float(np.sum(y[k - w:k + w] ** 2))

    seam = hf_at(0)
    interior = [hf_at(int(c)) for c in np.linspace(k * 2, n - k * 2, 400)]
    return {"jump_ratio": round(jump, 3), "hf_ratio_max": round(seam / (max(interior) + 1e-20), 3),
            "hf_ratio_median": round(seam / (float(np.median(interior)) + 1e-20), 3)}


# ----------------------------------------------------------------------------
# io / ffmpeg
# ----------------------------------------------------------------------------
def write_wav(path, x, subtype="PCM_24"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    sf.write(path, x, SR, subtype=subtype, format="WAV")


def write_flac16(path, x):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    q = np.round(np.clip(x, -1.0, 1.0) * 32767.0).astype(np.int16)
    sf.write(path, q, SR, subtype="PCM_16", format="FLAC")


def read_audio(path):
    x, sr = sf.read(path, dtype="float64", always_2d=True)
    assert sr == SR, (path, sr)
    return x


def _run(cmd, **kw):
    return subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, **kw)


def ebur128(path):
    """returns dict(I=integrated LUFS, M_max=max momentary LUFS, tp=true peak dBFS)"""
    r = _run(["ffmpeg", "-hide_banner", "-nostats", "-i", path, "-af", "ebur128=peak=true", "-f", "null", "-"])
    txt = r.stderr.decode("utf-8", "replace")
    ms = [float(v) for v in re.findall(r"\bM:\s*(-?\d+(?:\.\d+)?)", txt)]
    summ = txt[txt.rfind("Summary:"):] if "Summary:" in txt else ""
    mi = re.search(r"I:\s*(-?\d+(?:\.\d+)?)\s*LUFS", summ)
    mp = re.search(r"Peak:\s*(-?\d+(?:\.\d+)?)\s*dBFS", summ)
    return {"I": float(mi.group(1)) if mi else None,
            "M_max": max(ms) if ms else None,
            "tp": float(mp.group(1)) if mp else None}


def integrated_lufs(path):
    """integrated loudness with 0.01 LU resolution (ffmpeg loudnorm analysis pass)"""
    r = _run(["ffmpeg", "-hide_banner", "-nostats", "-i", path, "-af", "loudnorm=print_format=json", "-f", "null", "-"])
    m = re.search(r'"input_i"\s*:\s*"(-?\d+(?:\.\d+)?)"', r.stderr.decode("utf-8", "replace"))
    return float(m.group(1)) if m else None


def encode_m4a(wav, m4a):
    os.makedirs(os.path.dirname(m4a), exist_ok=True)
    r = _run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", wav, "-c:a", "aac", "-b:a", "192k",
              "-movflags", "+faststart", m4a])
    if r.returncode != 0:
        raise RuntimeError(r.stderr.decode("utf-8", "replace"))


def decode_s16(path):
    r = _run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", path, "-f", "s16le", "-ac", "2", "-ar", str(SR), "-"])
    if r.returncode != 0:
        raise RuntimeError(r.stderr.decode("utf-8", "replace"))
    return np.frombuffer(r.stdout, dtype="<i2").reshape(-1, 2).astype(np.float64) / 32768.0


def find_offset(ref, dec, max_lag=4096, seconds=6.0):
    """lag (samples) by which `dec` is delayed relative to `ref` (0 = sample aligned),
    plus the normalised correlation at that lag."""
    n = min(len(ref), len(dec), N(seconds))
    a = np.mean(st(ref)[:n], axis=1)
    b = np.mean(st(dec)[:n], axis=1)
    c = sg.fftconvolve(b, a[::-1])
    mid = n - 1
    seg = c[mid - max_lag: mid + max_lag + 1]
    lag = int(np.argmax(seg)) - max_lag
    return lag, float(np.max(seg) / (np.sqrt(np.sum(a ** 2) * np.sum(b ** 2)) + 1e-20))
