# -*- coding: utf-8 -*-
"""synth_core.py - numpy DSP toolbox for the Pikara Science Studio music generator.

Everything here is original, procedural synthesis: oscillators, envelopes,
filters, drums, effects (Freeverb-style reverb, ping-pong delay, chorus),
mastering (K-weighted loudness, bus compressor, look-ahead limiter) and the
ffmpeg encode / decode / measure helpers used by gen_music.py.

No samples, no third-party audio. CPU only (numpy + scipy).
"""
from __future__ import annotations

import functools
import math
import re
import subprocess

import numpy as np
from scipy import fft as sfft
from scipy import signal
from scipy.ndimage import minimum_filter1d, uniform_filter1d

SR = 48000
TAU = 2.0 * math.pi


def midi_hz(m):
    return 440.0 * 2.0 ** ((np.asarray(m, dtype=np.float64) - 69.0) / 12.0)


def db(x):
    return 10.0 ** (x / 20.0)


def to_db(x):
    return 20.0 * math.log10(max(float(x), 1e-12))


# --------------------------------------------------------------------------
# oscillators
# --------------------------------------------------------------------------
def _ph(freq, n, ph0=0.0):
    if np.ndim(freq) == 0:
        dt = float(freq) / SR
        return (ph0 + dt * np.arange(n)) % 1.0, dt
    dt = np.asarray(freq, dtype=np.float64)[:n] / SR
    return (ph0 + np.cumsum(dt) - dt) % 1.0, dt


def _blep(t, dt):
    """PolyBLEP residual for a unit downward step at phase wrap."""
    out = np.zeros_like(t)
    sc = np.ndim(dt) == 0
    m = t < dt
    x = t[m] / (dt if sc else dt[m])
    out[m] = x + x - x * x - 1.0
    m = t > 1.0 - dt
    x = (t[m] - 1.0) / (dt if sc else dt[m])
    out[m] = x * x + x + x + 1.0
    return out


def saw(freq, n, ph0=0.0):
    ph, dt = _ph(freq, n, ph0)
    return 2.0 * ph - 1.0 - _blep(ph, dt)


def pulse(freq, n, pw=0.5, ph0=0.0):
    """Band-limited pulse = difference of two PolyBLEP saws."""
    ph, dt = _ph(freq, n, ph0)
    ph2 = (ph - pw) % 1.0
    s1 = 2.0 * ph - 1.0 - _blep(ph, dt)
    s2 = 2.0 * ph2 - 1.0 - _blep(ph2, dt)
    return (2.0 * pw - 1.0) - (s1 - s2)


def tri(freq, n, ph0=0.0):
    ph, _ = _ph(freq, n, ph0)
    return 4.0 * np.abs(ph - 0.5) - 1.0


def sine(freq, n, ph0=0.0):
    ph, _ = _ph(freq, n, ph0)
    return np.sin(TAU * ph)


def supersaw(freq, n, rng, detune=0.012, mix=0.8):
    """7 detuned PolyBLEP saws spread over the stereo field -> (n, 2)."""
    offs = np.array([-1.0, -0.62, -0.21, 0.0, 0.19, 0.6, 1.0]) * detune
    pans = [-0.9, 0.6, -0.35, 0.0, 0.35, -0.6, 0.9]
    out = np.zeros((n, 2))
    for o, p in zip(offs, pans):
        s = saw(freq * (1.0 + o), n, rng.random())
        g = 1.0 if o == 0.0 else mix
        a = (p + 1.0) * math.pi / 4.0
        out[:, 0] += s * (g * math.cos(a))
        out[:, 1] += s * (g * math.sin(a))
    return out / 2.4


def fm(fc, n, ratio=1.0, index=1.0, ph0=0.0):
    """2-operator FM (phase modulation): sin(wc t + I sin(wm t))."""
    ph, _ = _ph(fc, n, ph0)
    return np.sin(TAU * ph + index * np.sin(TAU * ph * ratio))


def noise(n, rng):
    return rng.standard_normal(n)


def ks_pluck(freq, n, rng, t60=1.2, bright=0.5, pick=0.5):
    """Karplus-Strong plucked string, block-recursive (one block = one period).

    Rendered at an integer period then resampled so the pitch is exact.
    """
    D = max(8, int(SR / freq))
    f0 = SR / (D + 0.5)
    ratio = freq / f0
    m = int(n * ratio) + D + 4
    burst = rng.uniform(-1.0, 1.0, D)
    # pick-position comb + brightness smoothing of the excitation
    k = max(1, int(D * pick * 0.5))
    burst = burst - 0.6 * np.roll(burst, k)
    sm = max(1, int((1.0 - bright) * 10))
    if sm > 1:
        burst = np.convolve(np.concatenate([burst[-sm:], burst, burst[:sm]]),
                            np.ones(sm) / sm, 'same')[sm:-sm]
    burst -= burst.mean()
    burst /= (np.abs(burst).max() + 1e-9)
    g = 10.0 ** (-3.0 * (D / SR) / t60)
    s = 0.5 - 0.42 * bright * 0.5          # averaging weight (0.5 = darkest)
    nb = m // D + 2
    out = np.empty(nb * D)
    out[:D] = burst
    prev = burst
    last = 0.0
    for b in range(1, nb):
        sh = np.empty(D)
        sh[0] = last
        sh[1:] = prev[:-1]
        cur = g * ((1.0 - s) * prev + s * sh)
        last = prev[-1]
        out[b * D:(b + 1) * D] = cur
        prev = cur
    idx = np.arange(n) * ratio
    return np.interp(idx, np.arange(len(out)), out)


# --------------------------------------------------------------------------
# envelopes
# --------------------------------------------------------------------------
def adsr(ng, a, d, s, r):
    """ADSR for a gate of `ng` samples; returns len ng + release samples."""
    ng = max(1, int(ng))
    nr = max(16, int(r * SR))
    t = np.arange(ng) / SR
    a = max(a, 1e-4)
    e = np.where(t < a, t / a, s + (1.0 - s) * np.exp(-5.0 * (t - a) / max(d, 1e-4)))
    tr = np.arange(nr) / nr
    rel = e[-1] * np.exp(-5.0 * tr) * (1.0 - tr)
    return np.concatenate([e, rel])


def perc(n, tau, attack=0.001):
    t = np.arange(n) / SR
    e = np.exp(-t / tau)
    na = max(1, int(attack * SR))
    e[:na] *= np.linspace(0.0, 1.0, na, endpoint=False)
    return taper(e)


def taper(y, sec=0.008, head=0.0):
    k = min(len(y), max(2, int(sec * SR)))
    w = np.linspace(1.0, 0.0, k)
    if y.ndim == 2:
        y[-k:] *= w[:, None]
    else:
        y[-k:] *= w
    if head > 0:
        k = min(len(y), max(2, int(head * SR)))
        w = np.linspace(0.0, 1.0, k)
        if y.ndim == 2:
            y[:k] *= w[:, None]
        else:
            y[:k] *= w
    return y


# --------------------------------------------------------------------------
# filters
# --------------------------------------------------------------------------
def rbj(kind, f, q=0.7071, g=0.0):
    w = TAU * min(max(float(f), 10.0), SR * 0.45) / SR
    c, s = math.cos(w), math.sin(w)
    al = s / (2.0 * q)
    if kind == 'lp':
        b = [(1 - c) / 2, 1 - c, (1 - c) / 2]
        a = [1 + al, -2 * c, 1 - al]
    elif kind == 'hp':
        b = [(1 + c) / 2, -(1 + c), (1 + c) / 2]
        a = [1 + al, -2 * c, 1 - al]
    elif kind == 'bp':
        b = [al, 0.0, -al]
        a = [1 + al, -2 * c, 1 - al]
    elif kind == 'peak':
        A = 10.0 ** (g / 40.0)
        b = [1 + al * A, -2 * c, 1 - al * A]
        a = [1 + al / A, -2 * c, 1 - al / A]
    elif kind in ('ls', 'hs'):
        A = 10.0 ** (g / 40.0)
        sq = 2.0 * math.sqrt(A) * al
        if kind == 'ls':
            b = [A * ((A + 1) - (A - 1) * c + sq), 2 * A * ((A - 1) - (A + 1) * c),
                 A * ((A + 1) - (A - 1) * c - sq)]
            a = [(A + 1) + (A - 1) * c + sq, -2 * ((A - 1) + (A + 1) * c),
                 (A + 1) + (A - 1) * c - sq]
        else:
            b = [A * ((A + 1) + (A - 1) * c + sq), -2 * A * ((A - 1) + (A + 1) * c),
                 A * ((A + 1) + (A - 1) * c - sq)]
            a = [(A + 1) - (A - 1) * c + sq, 2 * ((A - 1) - (A + 1) * c),
                 (A + 1) - (A - 1) * c - sq]
    else:
        raise ValueError(kind)
    a0 = a[0]
    return np.array(b) / a0, np.array(a) / a0


def biquad(x, kind, f, q=0.7071, g=0.0):
    b, a = rbj(kind, f, q, g)
    return signal.lfilter(b, a, x, axis=0)


@functools.lru_cache(maxsize=256)
def _butter(order, f, btype):
    if isinstance(f, tuple):
        f = [min(max(v, 10.0), SR * 0.47) for v in f]
    else:
        f = min(max(f, 10.0), SR * 0.47)
    return signal.butter(order, f, btype=btype, fs=SR, output='sos')


def lp(x, f, order=2):
    return signal.sosfilt(_butter(order, float(f), 'low'), x, axis=0)


def hp(x, f, order=2):
    return signal.sosfilt(_butter(order, float(f), 'high'), x, axis=0)


def bp(x, f1, f2, order=2):
    return signal.sosfilt(_butter(order, (float(f1), float(f2)), 'band'), x, axis=0)


def sweep_filter(x, fc, q=0.7071, kind='lp', block=64, stages=1):
    """Time-varying biquad: coefficients updated every `block` samples,
    filter state carried across blocks (envelope / automation modulation)."""
    n = x.shape[0]
    y = np.empty(x.shape, dtype=np.float64)
    zis = [np.zeros((2,) + x.shape[1:]) for _ in range(stages)]
    fc = np.asarray(fc, dtype=np.float64)
    last_f = None
    b = a = None
    for i in range(0, n, block):
        j = min(n, i + block)
        f = fc[min(n - 1, i + block // 2)]
        if last_f is None or abs(f - last_f) > 1e-3 * last_f:
            b, a = rbj(kind, f, q)
            last_f = f
        seg = x[i:j]
        for k in range(stages):
            seg, zis[k] = signal.lfilter(b, a, seg, axis=0, zi=zis[k])
        y[i:j] = seg
    return y


def shaped_noise(n, rng, fn):
    """Exactly periodic (length n) noise with spectrum shaped by fn(freq_hz)."""
    X = sfft.rfft(rng.standard_normal(n))
    f = sfft.rfftfreq(n, 1.0 / SR)
    y = sfft.irfft(X * fn(f), n)
    return y / (np.sqrt(np.mean(y * y)) + 1e-12)


# --------------------------------------------------------------------------
# effects
# --------------------------------------------------------------------------
def comb_block(x, D, fb, damp):
    """Freeverb low-pass feedback comb, block-recursive (block = delay)."""
    n = len(x)
    y = np.zeros(n)
    buf = np.zeros(D)
    zi = np.zeros(1)
    b = [1.0 - damp]
    a = [1.0, -damp]
    for i in range(0, n, D):
        m = min(D, n - i)
        y[i:i + m] = buf[:m]
        f, zi = signal.lfilter(b, a, buf, zi=zi)
        nb = fb * f
        nb[:m] += x[i:i + m]
        buf = nb
    return y


def allpass_block(x, D, g=0.5):
    """Schroeder allpass (Freeverb form), block-recursive."""
    n = len(x)
    y = np.empty(n)
    buf = np.zeros(D)
    for i in range(0, n, D):
        m = min(D, n - i)
        xb = x[i:i + m]
        y[i:i + m] = buf[:m] - xb
        nb = g * buf
        nb[:m] += xb
        buf = nb
    return y


_COMBS = (1116, 1188, 1277, 1356, 1422, 1491, 1557, 1617)
_APS = (556, 441, 341, 225)


def freeverb_mono(x, rt=2.0, damp=0.35, size=1.0, spread=0):
    """Freeverb topology: 8 parallel LP-feedback combs -> 4 series allpasses.
    Feedback per comb is derived from the requested RT60."""
    sc = SR / 44100.0 * size
    acc = np.zeros(len(x))
    for c in _COMBS:
        D = int(round((c + spread) * sc))
        fbk = 10.0 ** (-3.0 * (D / SR) / rt)
        acc += comb_block(x, D, fbk, damp)
    y = acc / len(_COMBS)
    for a in _APS:
        y = allpass_block(y, int(round((a + spread) * sc)), 0.5)
    return y


@functools.lru_cache(maxsize=32)
def reverb_ir(rt=2.0, damp=0.35, predelay=0.015, lo=220.0, hi=6500.0, size=1.0):
    """Stereo impulse response of the Freeverb network above (the network is
    LTI, so convolving with its IR is identical to running it sample by
    sample, and far faster in numpy). Unit energy per channel."""
    n = int((rt * 1.35 + 0.4) * SR)
    pd = int(predelay * SR)
    out = np.zeros((n + pd, 2))
    for ch, spread in enumerate((0, 23)):
        x = np.zeros(n)
        x[0] = 1.0
        y = freeverb_mono(x, rt, damp, size, spread)
        # two extra diffusion allpasses to soften the comb "ring"
        y = allpass_block(y, 113 + 7 * ch, 0.6)
        y = allpass_block(y, 37 + 5 * ch, 0.6)
        y = hp(y, lo)
        y = lp(y, hi)
        k = int(0.25 * n)
        y[-k:] *= np.linspace(1.0, 0.0, k) ** 2
        y /= math.sqrt(np.sum(y * y) + 1e-12)
        out[pd:, ch] = y
    return out.astype(np.float32)


def convolve_reverb(x, ir):
    """x: (n,2) float32 -> wet (n,2). Slight L/R cross-feed into each tank."""
    n = x.shape[0]
    inl = 0.8 * x[:, 0] + 0.2 * x[:, 1]
    inr = 0.2 * x[:, 0] + 0.8 * x[:, 1]
    out = np.empty((n, 2), dtype=np.float32)
    out[:, 0] = signal.oaconvolve(inl, ir[:, 0])[:n]
    out[:, 1] = signal.oaconvolve(inr, ir[:, 1])[:n]
    return out


def pingpong(x, D, fb=0.4, lp_hz=3500.0, hp_hz=250.0, floor=0.012):
    """Tempo-synced feedback ping-pong delay (wet only). The feedback loop is
    LTI, so it is evaluated as its (finite) echo series: echo k is delayed
    k*D, attenuated fb**(k-1), filtered k times and alternates L/R."""
    n = x.shape[0]
    cur = (x[:, 0] + x[:, 1]) * 0.5
    cur = hp(cur, hp_hz)
    out = np.zeros((n, 2), dtype=np.float32)
    g = 1.0
    k = 1
    while g > floor and k * D < n:
        cur = lp(cur, lp_hz, 1)
        out[k * D:, (k - 1) % 2] += (g * cur[:n - k * D]).astype(np.float32)
        # a little bleed to the other side so it is not hard-panned
        out[k * D:, k % 2] += (0.25 * g * cur[:n - k * D]).astype(np.float32)
        g *= fb
        k += 1
    return out


def mod_delay(x, d_samples, ch):
    """y[n] = x[n - d[n]] with linear interpolation, one channel."""
    n = x.shape[0]
    idx = np.arange(n, dtype=np.float64) - d_samples
    np.clip(idx, 0.0, n - 1.001, out=idx)
    i0 = idx.astype(np.int64)
    fr = (idx - i0).astype(np.float32)
    col = x[:, ch]
    return col[i0] * (1.0 - fr) + col[i0 + 1] * fr


def chorus(x, phase, depth_ms=2.5, base_ms=9.0, mix=0.5):
    """Stereo chorus. `phase` = LFO phase array in radians (caller makes it
    loop-periodic so looped bodies stay seamless)."""
    out = np.empty_like(x)
    for ch in range(2):
        d = (base_ms + depth_ms * np.sin(phase + ch * math.pi / 2)) * (SR / 1000.0)
        out[:, ch] = (x[:, ch] + mix * mod_delay(x, d, ch)) / (1.0 + 0.5 * mix)
    return out


def wow_flutter(x, wow_phase, flut_phase, wow_ms=1.4, flut_ms=0.045):
    """Tape wow & flutter = slow + fast pitch wobble via a modulated delay."""
    out = np.empty_like(x)
    d = (4.0 + wow_ms * np.sin(wow_phase) + flut_ms * np.sin(flut_phase)) * (SR / 1000.0)
    for ch in range(2):
        out[:, ch] = mod_delay(x, d, ch)
    return out


def saturate(x, drive=1.5):
    return np.tanh(x * drive) / math.tanh(drive)


def widen(x, w):
    m = (x[:, 0] + x[:, 1]) * 0.5
    s = (x[:, 0] - x[:, 1]) * 0.5 * w
    out = np.empty_like(x)
    out[:, 0] = m + s
    out[:, 1] = m - s
    return out


def softclip(x, ceil, knee=0.7):
    th = ceil * knee
    ax = np.abs(x)
    over = ax > th
    y = x.copy()
    y[over] = np.sign(x[over]) * (th + (ceil - th) * np.tanh((ax[over] - th) / (ceil - th)))
    return y


# --------------------------------------------------------------------------
# mastering
# --------------------------------------------------------------------------
_K1 = (np.array([1.53512485958697, -2.69169618940638, 1.19839281085285]),
       np.array([1.0, -1.69065929318241, 0.73248077421585]))
_K2 = (np.array([1.0, -2.0, 1.0]),
       np.array([1.0, -1.99004745483398, 0.99007225036621]))


def lufs(x):
    """ITU-R BS.1770-4 integrated loudness of a (n,2) signal at 48 kHz."""
    y = signal.lfilter(_K1[0], _K1[1], x.astype(np.float64), axis=0)
    y = signal.lfilter(_K2[0], _K2[1], y, axis=0)
    p = np.sum(y * y, axis=1)
    blk, hop = int(0.4 * SR), int(0.1 * SR)
    if len(p) < blk:
        return -0.691 + 10 * math.log10(np.mean(p) + 1e-12)
    cs = np.concatenate([[0.0], np.cumsum(p)])
    st = np.arange(0, len(p) - blk + 1, hop)
    z = (cs[st + blk] - cs[st]) / blk
    l = -0.691 + 10 * np.log10(z + 1e-12)
    z1 = z[l > -70.0]
    if len(z1) == 0:
        return -70.0
    rel = -0.691 + 10 * math.log10(np.mean(z1)) - 10.0
    z2 = z[(l > -70.0) & (l > rel)]
    return -0.691 + 10 * math.log10(np.mean(z2) + 1e-12)


def true_peak_db(x):
    y = signal.resample_poly(x, 4, 1, axis=0)
    return to_db(np.abs(y).max())


def comp_gain(x, thresh_db=-17.0, ratio=2.0, knee_db=8.0, det_ms=40.0, smooth_ms=120.0):
    """Gentle feed-forward bus compressor gain curve (causal RMS detector)."""
    p = np.max(x.astype(np.float64) ** 2, axis=1)
    k = math.exp(-1.0 / (det_ms * 0.001 * SR))
    env = signal.lfilter([1 - k], [1, -k], p)
    lev = 10.0 * np.log10(env + 1e-12)
    over = lev - thresh_db
    # soft knee
    gr = np.where(over <= -knee_db / 2, 0.0,
                  np.where(over >= knee_db / 2, over,
                           (over + knee_db / 2) ** 2 / (2 * knee_db)))
    gr_db = -gr * (1.0 - 1.0 / ratio)
    k2 = math.exp(-1.0 / (smooth_ms * 0.001 * SR))
    gr_db = signal.lfilter([1 - k2], [1, -k2], gr_db)
    return (10.0 ** (gr_db / 20.0)).astype(np.float32)


def limiter_gain(x, ceil, look=240):
    """Look-ahead brickwall limiter gain: sliding minimum of the required
    gain followed by a moving-average smoother (never exceeds requirement)."""
    pk = np.max(np.abs(x), axis=1)
    req = np.minimum(1.0, ceil / np.maximum(pk, 1e-9))
    g = minimum_filter1d(req, size=2 * look + 1, mode='nearest')
    g = uniform_filter1d(g, size=look + 1, mode='nearest')
    return g.astype(np.float32)


# --------------------------------------------------------------------------
# analysis helpers
# --------------------------------------------------------------------------
def spectral_stats(x):
    """centroid (Hz), share of energy in 1-4 kHz, onset density (per s),
    low share (<200 Hz) of a (n,2) signal."""
    m = x.mean(axis=1)
    f, t, Z = signal.stft(m, fs=SR, nperseg=2048, noverlap=1024, padded=False, boundary=None)
    P = np.abs(Z) ** 2
    tot = P.sum() + 1e-20
    centroid = float((P.sum(axis=1) * f).sum() / tot)
    share = float(P[(f >= 1000) & (f < 4000)].sum() / tot)
    low = float(P[f < 200].sum() / tot)
    mag = np.log1p(30.0 * np.abs(Z) / (np.abs(Z).max() + 1e-12))
    flux = np.maximum(mag[:, 1:] - mag[:, :-1], 0.0).sum(axis=0)
    thr = np.median(flux) + 1.0 * flux.std()
    pk, _ = signal.find_peaks(flux, height=thr, distance=3)
    dens = len(pk) / (len(m) / SR)
    return dict(centroid=round(centroid, 1), share_1k_4k=round(share, 4),
                share_lt200=round(low, 4), onsets_per_s=round(dens, 2))


# --------------------------------------------------------------------------
# ffmpeg helpers
# --------------------------------------------------------------------------
def ff_encode(wav, m4a):
    subprocess.run(['ffmpeg', '-y', '-v', 'error', '-i', wav, '-c:a', 'aac', '-b:a', '192k',
                    '-movflags', '+faststart', m4a], check=True)


def ff_decode(path):
    r = subprocess.run(['ffmpeg', '-v', 'error', '-i', path, '-f', 's16le', '-ac', '2',
                        '-ar', '48000', '-'], check=True, capture_output=True)
    return np.frombuffer(r.stdout, dtype='<i2').reshape(-1, 2).astype(np.float32) / 32768.0


def ff_loudness(path, start=None, end=None):
    """(integrated LUFS, true peak dBTP) via ffmpeg ebur128, optionally on a
    sample range [start, end)."""
    af = 'ebur128=peak=true'
    if start is not None:
        af = 'atrim=start_sample=%d:end_sample=%d,asetpts=N/SR/TB,%s' % (start, end, af)
    r = subprocess.run(['ffmpeg', '-hide_banner', '-nostats', '-i', path, '-af', af,
                        '-f', 'null', '-'], capture_output=True, text=True,
                       encoding='utf-8', errors='replace')
    txt = r.stderr[r.stderr.rfind('Summary:'):]
    i = re.search(r'I:\s+(-?[\d.]+) LUFS', txt)
    p = re.search(r'Peak:\s+(-?[\d.]+|-inf) dBFS', txt)
    li = float(i.group(1)) if i else float('nan')
    tp = float(p.group(1)) if p and p.group(1) != '-inf' else -120.0
    return li, tp


def ff_duration(path):
    r = subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'format=duration',
                        '-of', 'default=nw=1:nk=1', path], capture_output=True, text=True)
    return float(r.stdout.strip())


def find_offset(src, dec, search=4096):
    """Sample offset of `dec` relative to `src` (positive = decoded is late),
    from the cross-correlation of a window around the strongest transient."""
    a = src.mean(axis=1)
    b = dec.mean(axis=1)
    n = min(len(a), len(b))
    c = int(np.argmax(np.abs(a[:n])))
    w0 = max(search, min(c - 8192, n - 32768 - search))
    w0 = max(w0, 0)
    w1 = min(n - search, w0 + 32768)
    if w1 - w0 < 2048:
        w0, w1 = 0, n
        search = 0
    ref = a[w0:w1]
    seg = b[max(0, w0 - search):min(n, w1 + search)]
    cc = signal.correlate(seg, ref, mode='valid')
    return int(np.argmax(cc)) - (w0 - max(0, w0 - search))
