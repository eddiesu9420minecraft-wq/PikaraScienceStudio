"""Narration flow: a cleaned copy of each voiced line, so lines join into one continuous explanation.

The original CosyVoice file (<line>.mp3) is never modified. The voice stage writes `_flow/<line>.wav` next to it and
records in <line>.json under "flow": the source SHA, the edits and the word boundaries mapped to the new times.
build_timeline.py plays the copy only while its source SHA still matches the .mp3 (a re-voiced line falls back to the
original until the voice stage runs again); copy_pair (re-voice promote / restore / archive) carries the copy along.

What it fixes (measured with voice_flow_check.py on real productions, docs/VOICE_FLOW_REPORT.md):
1. Silence at the start / end of a clip (0.01–0.6 s, random) is trimmed to a fixed 0.05 s / 0.12 s, so the gap between
   two sentences is the script's `pauseAfter` and not pauseAfter + random clip padding.
2. Pauses INSIDE a line: a silence ≥ 0.22 s at a point with no punctuation (the model's mid-phrase hiccup) is shortened
   to 0.10 s; pauses after punctuation are kept, only capped (comma 0.32 s, sentence end 0.50 s). Only frames below
   the speech floor are ever removed — never a syllable. Cuts are at zero crossings with 8 ms crossfades.
3. Loudness: each line's speech level is brought to the same target (± 8 dB at most, peak ≤ −1 dBFS), so a quiet
   sentence no longer drops out between louder ones (measured spread on EP16: −32 … −16 dB).
Without word boundaries (alignment failed) only 1 and 3 and the 0.50 s cap apply.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

import numpy as np

from voice_flow_check import HOP, PUNCT, frames_db, runs, speech_edges, speech_mask

VERSION = 5
DIR = "_flow"
# v5: breath / murmur beyond the aligned words (see _clamp_to_words)
JUNK_MIN, JUNK_MARGIN, JUNK_REL, JUNK_PEAK, JUNK_DECAY = 0.45, 0.30, 15.0, 10.0, 0.10
# Safety buffer kept before the first and after the last speech frame. The lead is inside the 30–50 ms window that
# protects soft onsets (the speech floor is 38 dB below the loud level, so the first consonant is already "speech");
# the trail is longer because voices decay into room tone.
LEAD, TRAIL = 0.04, 0.12
# What may be edited INSIDE a line (v2, 2026-12-05): natural pauses are left exactly as spoken. Pauses after
# punctuation are no longer capped unless PIKARA_VOICE_FLOW_CAPS=1, and a silence in the middle of a phrase with no
# punctuation (≥ 0.22 s) is no longer shortened unless PIKARA_VOICE_FLOW_STALLS=1. Measured on EP20 zh-CN (100 lines,
# Whisper re-transcription of the copies): with stall shortening on, 「改成 [0.25 s] 五十了」 became 「改成布施了」 —
# closing a pause can glue two words together, so it is opt-in. The default now only touches the clip's edges.
import os as _os
CAPS = _os.environ.get("PIKARA_VOICE_FLOW_CAPS", "0") == "1"
STALLS = _os.environ.get("PIKARA_VOICE_FLOW_STALLS", "0") == "1"
# v4: a pause that sits exactly on a comma「，」 or an enumeration comma「、」 and is longer than natural conversation
# (> 180 ms / > 100 ms) is shortened into 120–180 ms / 60–100 ms (voice_pauses.py: position from the alignment, only
# truly quiet frames are removed, breaths and consonants stay, nothing is ever lengthened). PIKARA_VOICE_FLOW_COMMAS=0
# turns it off.
COMMAS = _os.environ.get("PIKARA_VOICE_FLOW_COMMAS", "1") != "0"
PLAIN_MIN, PLAIN_TO = 0.22, 0.10
COMMA_CAP, STOP_CAP, UNKNOWN_CAP = 0.32, 0.50, 0.50
TARGET_DB, MAX_GAIN, PEAK = -20.0, 8.0, 0.89
FADE = 0.008
STOP = re.compile(r"[。！？!?；;…]|\.(?!\d)")


def flow_path(mp3: Path) -> Path:
    mp3 = Path(mp3)
    return mp3.parent / DIR / f"{mp3.stem}.wav"


def sha16(p: Path) -> str:
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()[:16]


def pause_kind(t0: float, bounds: list[dict], text: str) -> str:
    """'stop' / 'comma' after punctuation, 'plain' in the middle of a phrase, 'unknown' without boundaries."""
    if not bounds:
        return "unknown"
    k = sum(1 for b in bounds if b["end"] <= t0 + 0.05)
    if k == 0:
        return "comma"
    seen = 0
    for i, ch in enumerate(text):
        if ch.strip() and not PUNCT.match(ch):
            seen += 1
            if seen == k:
                nxt = text[i + 1:i + 3]
                if STOP.search(nxt):
                    return "stop"
                return "comma" if PUNCT.search(nxt) else "plain"
    return "comma"


def _zc(x: np.ndarray, i: int, win: int) -> int:
    """nearest zero crossing to sample i within ±win."""
    a, b = max(1, i - win), min(len(x) - 1, i + win)
    if b <= a:
        return i
    seg = x[a - 1:b]
    z = np.where(np.signbit(seg[:-1]) != np.signbit(seg[1:]))[0]
    if len(z) == 0:
        return i
    return int(a + z[np.argmin(np.abs(a + z - i))])


def _is_junk(seg: np.ndarray, loud: float) -> bool:
    """murmur, not words: 90 % of the frames ≥ JUNK_REL dB under the loud level and no frame within JUNK_PEAK dB of it
    (a 10 ms click of −28 dB in a −45 dB breath does not make it a word; t41-s03-01)."""
    return bool(len(seg)) and float(np.percentile(seg, 90)) < loud - JUNK_REL and float(seg.max()) < loud - JUNK_PEAK


def _clamp_to_words(db: np.ndarray, first: int, last: int, thr: dict, bounds: list[dict], text: str) -> tuple[int, int, dict]:
    """v5: CosyVoice sometimes adds a breath / murmur of 0.5–1.8 s after the last word (or before the first) that is
    loud enough to count as "speech" for the level detector (test041 t41-s01-02: 1.6 s at −35 dB after 「八個」, the
    subtitle vanished 1.8 s before the clip ended). When the alignment matched the first / last character of the line
    and the audio beyond it (+ a margin for Whisper's timing) stays ≥ JUNK_REL dB under the loud level, the edge moves
    to the last strong frame inside the margin. Words are never cut: no clamp without a matched end character."""
    junk: dict = {}
    chars = [c.lower() for c in text if c.strip() and not PUNCT.match(c)]
    bs = [b for b in bounds if (b.get("text") or "").strip()]
    if not (chars and bs):
        return first, last, junk
    loud, strong = thr["loudDb"], thr["strongDb"]
    we, ws = max(b["end"] for b in bs), min(b["start"] for b in bs)
    if bs[-1]["text"].strip().lower()[-1:] == chars[-1] and last * HOP > we + JUNK_MIN:
        lim = min(last, int((we + JUNK_MARGIN) / HOP))
        idx = np.where(db[:lim] >= loud - JUNK_REL)[0]  # last clearly voiced frame of the words
        if len(idx):
            k = int(idx[-1])  # + the syllable's decay (strong frames, ≤ JUNK_DECAY)
            while k + 1 < last and db[k + 1] >= strong and (k + 1 - idx[-1]) * HOP <= JUNK_DECAY:
                k += 1
            if k + 1 < last and _is_junk(db[k + 1:last], loud):
                junk["tailJunkSec"] = round((last - k - 1) * HOP, 3)
                last = k + 1
    if bs[0]["text"].strip().lower()[:1] == chars[0] and ws - first * HOP > JUNK_MIN:
        lo = max(first, int((ws - JUNK_MARGIN) / HOP))
        idx = np.where(db[lo:last] >= loud - JUNK_REL)[0]
        if len(idx):
            k = lo + int(idx[0])  # first clearly voiced frame, minus a soft onset (strong frames, ≤ JUNK_DECAY)
            while k - 1 > first and db[k - 1] >= strong and (lo + idx[0] - (k - 1)) * HOP <= JUNK_DECAY:
                k -= 1
            if k > first and _is_junk(db[first:k], loud):
                junk["leadJunkSec"] = round((k - first) * HOP, 3)
                first = k
    return first, last, junk


def process(x: np.ndarray, sr: int, bounds: list[dict], text: str) -> tuple[np.ndarray, list[dict], dict]:
    db = frames_db(x, sr)
    mask, floor = speech_mask(db)
    edge = speech_edges(db)
    if edge is None:
        return x, bounds, {"skipped": "no speech"}
    # clip edges from the two-threshold detector (faint hiss before the first word is not speech); pauses inside
    # the line still come from the sensitive mask
    first, last, thr = edge
    first, last, junk = _clamp_to_words(db, first, last, thr, bounds, text)
    keep: list[tuple[int, int]] = []  # sample ranges kept, in order
    edits = []
    s_lead = _zc(x, max(0, int((first * HOP - LEAD) * sr)), int(0.004 * sr))
    pos = s_lead
    from voice_pauses import pauses as _pauses
    found, _ = _pauses(x, sr, text, bounds) if bounds else ([], {})
    by_start = {round(p["t0"], 3): p for p in found}
    for a, b in runs(mask[first:last], False):
        a, b = first + a, first + b
        dur = (b - a) * HOP
        kind = pause_kind(a * HOP, bounds, text)
        target = {"plain": PLAIN_TO if (STALLS and dur >= PLAIN_MIN) else dur,
                  "comma": min(dur, COMMA_CAP) if CAPS else dur, "stop": min(dur, STOP_CAP) if CAPS else dur,
                  "unknown": min(dur, UNKNOWN_CAP) if CAPS else dur}[kind]
        c0 = c1 = None
        pz = by_start.get(round(a * HOP, 3))
        if COMMAS and pz and pz.get("target") is not None:
            # comma / enumeration comma, located by the alignment: remove only from the truly quiet part of the pause
            qa, qb = pz["quiet"]
            removable = min(dur - pz["target"], (qb - qa) * HOP - 0.02)
            if removable >= 0.03:
                mid = (qa + qb) / 2 * HOP
                c0 = _zc(x, int((mid - removable / 2) * sr), int(0.004 * sr))
                c1 = _zc(x, int((mid + removable / 2) * sr), int(0.004 * sr))
                target = dur - removable
                kind = pz["kind"] + ("~" if pz.get("inferred") else "")
        if c0 is None:
            if dur - target < 0.03:
                continue
            c0 = _zc(x, int((a * HOP + target / 2) * sr), int(0.004 * sr))
            c1 = _zc(x, int((b * HOP - target / 2) * sr), int(0.004 * sr))
        if c1 <= c0:
            continue
        keep.append((pos, c0))
        pos = c1
        edits.append({"at": round(a * HOP, 3), "was": round(dur, 3), "now": round(target, 3), "kind": kind,
                      **({"punct": pz["punct"], "before": pz.get("before"), "after": pz.get("after")} if pz and kind.rstrip("~") in ("comma", "enum") else {})})
    s_end = _zc(x, min(len(x), int((last * HOP + TRAIL) * sr)), int(0.004 * sr))
    keep.append((pos, max(pos, s_end)))
    # join with short crossfades (the removed parts are silence, so the crossfade only smooths the floor noise)
    f = int(FADE * sr)
    y = x[keep[0][0]:keep[0][1]].copy()
    for s0, s1 in keep[1:]:
        seg = x[s0:s1]
        if len(y) > f and len(seg) > f:
            r = np.linspace(0, 1, f, dtype=np.float32)
            y = np.concatenate([y[:-f], y[-f:] * (1 - r) + seg[:f] * r, seg[f:]])
        else:
            y = np.concatenate([y, seg])
    # fade the outer edges so the clip never starts or ends on a non-zero sample
    e = min(f, len(y) // 4)
    if e > 0:
        y[:e] *= np.linspace(0, 1, e, dtype=np.float32)
        y[-e:] *= np.linspace(1, 0, e, dtype=np.float32)
    # loudness: speech frames' median level → target
    ydb = frames_db(y, sr)
    ym, _ = speech_mask(ydb)
    level = float(np.median(ydb[ym])) if ym.any() else TARGET_DB
    gain = float(np.clip(TARGET_DB - level, -MAX_GAIN, MAX_GAIN))
    peak = float(np.abs(y).max()) or 1.0
    gain = min(gain, 20 * np.log10(PEAK / peak))
    y = (y * (10 ** (gain / 20))).astype(np.float32)

    # map original times → new times (boundaries, edits)
    def tmap(t: float) -> float:
        """original time → time in the copy (a time inside a removed silence maps to the join)."""
        s_ = t * sr
        out = 0.0
        for i, (k0, k1) in enumerate(keep):
            ov = f if i > 0 else 0
            if s_ < k0:
                return max(0.0, out) / sr
            if s_ <= k1:
                return max(0.0, out - ov + (s_ - k0)) / sr
            out += (k1 - k0) - ov
        return out / sr

    nb = [{**b, "start": round(max(0.0, tmap(b["start"])), 3), "end": round(max(0.0, tmap(b["end"])), 3)} for b in bounds]
    info = {"lead": round(first * HOP, 3), "trail": round((len(db) - last) * HOP, 3), "leadKept": LEAD, "trailKept": TRAIL, "thresholds": thr,
            "headCutSec": round(s_lead / sr, 3), "tailCutSec": round((len(x) - max(pos, s_end)) / sr, 3), "edits": edits,
            "removedSec": round((len(x) - len(y)) / sr, 3), "gainDb": round(gain, 1), "speechDb": round(level, 1), **junk}
    return y, nb, info


def ensure_flow(mp3: Path, meta: dict, sr_out: int = 24000) -> dict | None:
    """Write _flow/<line>.wav for mp3 (cached by source SHA + VERSION); returns the meta["flow"] record."""
    import subprocess
    mp3 = Path(mp3)
    src = sha16(mp3)
    old = meta.get("flow") or {}
    dst = flow_path(mp3)
    mode = f"caps={int(CAPS)},stalls={int(STALLS)},commas={int(COMMAS)}"
    if old.get("sourceSha") == src and old.get("version") == VERSION and old.get("mode") == mode and dst.exists():
        return old
    raw = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-i", str(mp3), "-ac", "1", "-ar", str(sr_out), "-f", "f32le", "-"],
                         capture_output=True, check=True).stdout
    x = np.frombuffer(raw, dtype=np.float32).copy()
    text = meta.get("ttsText") or meta.get("speak") or ""
    bounds = meta.get("boundaries") or []
    if meta.get("boundaryText") == "subtitle":  # boundaries follow the subtitle text (Japanese)
        text = meta.get("subtitle") or text
    y, nb, info = process(x, sr_out, bounds, text)
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(dst.stem + ".part.wav")
    pcm = (np.clip(y, -1, 1) * 32767).astype("<i2").tobytes()
    subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-y", "-f", "s16le", "-ar", str(sr_out), "-ac", "1", "-i", "pipe:0", "-c:a", "pcm_s16le", str(tmp)],
                   input=pcm, check=True, capture_output=True)
    tmp.replace(dst)
    return {"version": VERSION, "mode": mode, "sourceSha": src, "duration": round(len(y) / sr_out, 4), "boundaries": nb, **info}


if __name__ == "__main__":
    import sys
    sys.stdout.reconfigure(encoding="utf-8")
    for p in sys.argv[1:]:
        mp3 = Path(p)
        mj = mp3.with_suffix(".json")
        meta = json.loads(mj.read_text(encoding="utf-8")) if mj.exists() else {}
        rec = ensure_flow(mp3, meta)
        print(mp3.name, json.dumps({k: v for k, v in rec.items() if k != "boundaries"}, ensure_ascii=False))
