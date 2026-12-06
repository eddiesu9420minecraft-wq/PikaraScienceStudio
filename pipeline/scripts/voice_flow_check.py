"""Narration flow check: where does the voice-over stutter, pause oddly or sound stitched together?

    python scripts/voice_flow_check.py --root <project> --seq ep02 [--mix <final .mp4/.wav>] [--json out.json]

Measures (no model, CPU only; numpy / scipy / librosa from the voice environment):
- per line (the file the timeline plays, and the raw CosyVoice file when the timeline uses a _tempo/ copy):
  leading / trailing silence; pauses INSIDE the line (≥ 0.18 s below the speech floor), each classified by the text at
  that point using the line's Whisper character boundaries: after punctuation = expected, otherwise = abnormal;
  clicks (sample-to-sample jumps far above the local level); pitch jumps (> 7 semitones between consecutive voiced
  10 ms frames inside one speech run); speech rate (text units per second of speech, pauses excluded); loudness.
- across lines: spread of speech rate, loudness and median pitch (sentences that "do not belong together");
  the effective silence between consecutive lines on the timeline (end of speech → start of next speech).
- final mix (optional): silences inside spans where the timeline has speech; clicks inside speech.
Thresholds are conservative and printed with the results; the JSON keeps every measurement for A/B comparison.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

import numpy as np

SR = 24000
HOP = 0.010  # s
PUNCT = re.compile(r"[，。、！？；：,.!?;:…—–\-「」『』（）()\"“”]")
UNIT = re.compile(r"[぀-ヿ㐀-鿿가-힯]|[A-Za-zÀ-ÿ0-9]+")


def load(path: Path, sr: int = SR) -> np.ndarray:
    raw = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-i", str(path), "-ac", "1", "-ar", str(sr), "-f", "f32le", "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, dtype=np.float32).copy()


def frames_db(x: np.ndarray, sr: int = SR) -> np.ndarray:
    n = int(HOP * sr)
    m = len(x) // n
    if m == 0:
        return np.array([-120.0])
    f = x[: m * n].reshape(m, n)
    return 20 * np.log10(np.sqrt((f ** 2).mean(axis=1)) + 1e-9)


def speech_mask(db: np.ndarray) -> tuple[np.ndarray, float]:
    """Speech = frames above max(-50 dBFS, loud level − 38 dB); short gaps (< 60 ms) inside speech are closed."""
    loud = np.percentile(db, 95) if len(db) else -120
    floor = max(-50.0, loud - 38.0)
    m = db > floor
    # close tiny gaps (stop consonants) and drop tiny blips
    out = m.copy()
    i = 0
    while i < len(m):
        if not m[i]:
            j = i
            while j < len(m) and not m[j]:
                j += 1
            if 0 < i and j < len(m) and (j - i) * HOP < 0.06:
                out[i:j] = True
            i = j
        else:
            i += 1
    return out, floor


# ---- where a clip's speech really starts and ends (v0.4, 2026-12-05) ----
# speech_mask() uses one low threshold (down to −50 dBFS), which is right for finding pauses but not for the clip's
# edges: CosyVoice often puts 0.1–0.7 s of faint hiss / breath (−47…−50 dBFS, right at that floor) before the first
# word, and such a clip was measured as "no leading silence" and never trimmed. The edges use two thresholds instead:
#   strong  = loud level − 25 dB : a frame this loud is certainly speech (vowels, most consonants)
#   soft    = max(noise floor + 8 dB, loud − 45 dB) : quiet but audible sound attached to speech
# The first / last strong frame is found, then the edge is extended over adjacent soft frames — at most 0.15 s before
# (a soft consonant such as f, s, h, 嘶 before the vowel) and 0.25 s after (the voice's decay). The safety buffer
# (voice_flow.LEAD / TRAIL) is added on top of that. Nothing at or above the strong level can ever be trimmed.
STRONG_REL, SOFT_REL, SOFT_ABOVE_NOISE = 25.0, 45.0, 8.0
EXTEND_BEFORE, EXTEND_AFTER = 0.15, 0.25


def speech_edges(db: np.ndarray, fixed: dict | None = None) -> tuple[int, int, dict] | None:
    """(first frame, end frame (exclusive), thresholds) of the clip's speech, or None when there is none.
    `fixed` = thresholds measured on another version of the same clip (strongDb, softDb, loudDb, noiseDb): a trimmed
    copy has almost no silent frames left, so its own noise estimate is not comparable with the original's."""
    if len(db) == 0:
        return None
    loud = float(fixed["loudDb"]) if fixed else float(np.percentile(db, 95))
    noise = float(fixed["noiseDb"]) if fixed else float(np.percentile(db, 5))
    strong = float(fixed["strongDb"]) if fixed else loud - STRONG_REL
    soft = float(fixed["softDb"]) if fixed else max(noise + SOFT_ABOVE_NOISE, loud - SOFT_REL)
    idx = np.where(db >= strong)[0]
    if len(idx) == 0 or loud < -55:
        return None
    first, last = int(idx[0]), int(idx[-1])
    lim = int(EXTEND_BEFORE / HOP)
    k = first
    while k > 0 and first - (k - 1) <= lim and db[k - 1] >= soft:
        k -= 1
    first = k
    lim = int(EXTEND_AFTER / HOP)
    k = last
    while k + 1 < len(db) and (k + 1) - last <= lim and db[k + 1] >= soft:
        k += 1
    return first, k + 1, {"loudDb": round(loud, 1), "noiseDb": round(noise, 1), "strongDb": round(strong, 1), "softDb": round(soft, 1)}


def runs(mask: np.ndarray, value: bool) -> list[tuple[int, int]]:
    r, i = [], 0
    while i < len(mask):
        if mask[i] == value:
            j = i
            while j < len(mask) and mask[j] == value:
                j += 1
            r.append((i, j))
            i = j
        else:
            i += 1
    return r


def clicks(x: np.ndarray, sr: int = SR) -> list[float]:
    """Discontinuities: the second difference (prediction error of a straight-line continuation) jumps far above its
    local RMS (±10 ms) and above 0.06 full scale. Steep but smooth waveforms (loud vowels, plosive onsets) have a small
    second difference, so they are not counted; a cut, a splice or a dropped block is. ≥ 20 ms apart."""
    if len(x) < 200:
        return []
    e = np.abs(x[2:] - 2 * x[1:-1] + x[:-2])
    k = int(0.01 * sr)
    c = np.cumsum(np.pad(e ** 2, (k, k), mode="edge"))
    rms = np.sqrt((c[2 * k:] - c[:-2 * k]) / (2 * k))[: len(e)]
    hit = np.where((e > 8 * (rms + 1e-4)) & (e > 0.06))[0]
    out, last = [], -1e9
    for h in hit:
        if h - last > 0.02 * sr:
            out.append(round((h + 1) / sr, 3))
            last = h
    return out


def pitch(x: np.ndarray, sr: int = SR) -> np.ndarray:
    import librosa
    f0, voiced, _ = librosa.pyin(x, fmin=65, fmax=500, sr=sr, frame_length=1024, hop_length=int(HOP * sr))
    f0 = np.where(voiced, f0, np.nan)
    return f0


def pitch_jumps(f0: np.ndarray, mask: np.ndarray) -> list[float]:
    out = []
    n = min(len(f0), len(mask))
    for i in range(1, n):
        a, b = f0[i - 1], f0[i]
        if mask[i] and mask[i - 1] and np.isfinite(a) and np.isfinite(b):
            st = abs(12 * np.log2(b / a))
            if st > 7:
                out.append(round(i * HOP, 2))
    return out


def classify_pause(t0: float, t1: float, bounds: list[dict], text: str) -> str:
    """'expected' when the character before the pause is followed by punctuation in the text, else 'abnormal'."""
    if not bounds:
        return "unknown"
    before = [b for b in bounds if b["end"] <= t0 + 0.05]
    if not before:
        return "expected"  # before the first word
    k = len(before)  # characters spoken before the pause
    # walk the text: count the same spoken units (letters/kana/hangul/hanzi as Whisper boundaries do, one per char)
    seen = 0
    for i, ch in enumerate(text):
        if ch.strip() and not PUNCT.match(ch):
            seen += 1
            if seen == k:
                rest = text[i + 1:i + 4]
                return "expected" if PUNCT.search(rest[:2]) else "abnormal"
    return "expected"


def analyze_line(path: Path, meta: dict | None, text: str) -> dict:
    x = load(path)
    db = frames_db(x)
    mask, floor = speech_mask(db)
    sp = runs(mask, True)
    res: dict = {"file": path.name, "dur": round(len(x) / SR, 3)}
    if not sp:
        res["empty"] = True
        return res
    first, last = sp[0][0], sp[-1][1]
    res["lead"] = round(first * HOP, 3)
    res["trail"] = round((len(db) - last) * HOP, 3)
    bounds = (meta or {}).get("boundaries") or []
    pauses = []
    for a, b in runs(mask[first:last], False):
        dur = (b - a) * HOP
        if dur >= 0.18:
            t0, t1 = (first + a) * HOP, (first + b) * HOP
            pauses.append({"at": round(t0, 2), "dur": round(dur, 2), "kind": classify_pause(t0, t1, bounds, text)})
    res["pauses"] = pauses
    speech_s = mask[first:last].sum() * HOP
    units = len(UNIT.findall(text))
    res["rate"] = round(units / speech_s, 2) if speech_s > 0 else None
    res["loud"] = round(float(np.percentile(db[mask], 50)), 1)
    res["clicks"] = clicks(x[int(first * HOP * SR): int(last * HOP * SR)])
    f0 = pitch(x)
    res["f0med"] = round(float(np.nanmedian(f0)), 1) if np.isfinite(f0).any() else None
    res["pitchJumps"] = pitch_jumps(f0, mask)
    res["_speech"] = (round(first * HOP, 3), round(last * HOP, 3))
    return res


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root")
    ap.add_argument("--seq", default="")
    ap.add_argument("--voice-dir", help="analyze every <line>.mp3 + .json in this folder (no timeline: no gaps / mix)")
    ap.add_argument("--wav-dir", help="A/B: analyze <dir>/<id>.wav for the lines in --texts (voice_flow_ab.py output)")
    ap.add_argument("--texts", help="lines.json from voice_flow_ab.py (id, tts)")
    ap.add_argument("--asr", help="faster-whisper model dir: transcribe each file (CER, character timings for pauses)")
    ap.add_argument("--lang", default="zh")
    ap.add_argument("--asr-device", default="cuda")
    ap.add_argument("--mix")
    ap.add_argument("--json")
    ap.add_argument("--no-pitch", action="store_true")
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    asr = None
    if a.asr:
        from faster_whisper import WhisperModel
        from asr_norm import norm_cer
        try:
            if a.asr_device == "cpu":
                raise RuntimeError("cpu requested")
            asr = WhisperModel(a.asr, device="cuda", compute_type="float16")
        except Exception:  # noqa: BLE001
            asr = WhisperModel(a.asr, device="cpu", compute_type="int8", cpu_threads=6)
        import opencc
        cc = opencc.OpenCC("s2twp") if a.lang == "zh" else None

        def transcribe(path: Path, text: str) -> tuple[list[dict], float, str]:
            segs, _ = asr.transcribe(str(path), language=a.lang, word_timestamps=True, beam_size=5, vad_filter=False, condition_on_previous_text=False)
            bounds, hyp = [], ""
            for sg in segs:
                for w in sg.words or []:
                    t = cc.convert(w.word) if cc else w.word
                    chars = [c for c in t if c.strip() and not PUNCT.match(c)]
                    hyp += t
                    for i, c in enumerate(chars):
                        d = (w.end - w.start) / max(1, len(chars))
                        bounds.append({"text": c, "start": w.start + i * d, "end": w.start + (i + 1) * d})
            return bounds, round(norm_cer(text, hyp), 4), hyp

    if a.wav_dir:
        texts = json.loads(Path(a.texts).read_text(encoding="utf-8"))
        lines = [{"id": t["id"], "start": 0.0, "subtitle": t["text"], "speak": t.get("tts") or t["text"], "audio": str(Path(a.wav_dir) / f"{t['id']}.wav")} for t in texts]
        tl = {"lines": lines, "voiceTempo": {"tempo": None}}
        root = Path(".")
        a.mix = None
        a.voice_dir = a.wav_dir
    elif a.voice_dir:
        vd = Path(a.voice_dir)
        lines = []
        for mp3 in sorted(vd.glob("*.mp3")):
            mj = mp3.with_suffix(".json")
            m = json.loads(mj.read_text(encoding="utf-8")) if mj.exists() else {}
            lines.append({"id": mp3.stem, "start": 0.0, "subtitle": m.get("subtitle", ""), "speak": m.get("speak"), "audio": str(mp3)})
        tl = {"lines": lines, "voiceTempo": {"tempo": None}}
        root = Path(".")
        a.mix = None
    else:
        root = Path(a.root)
        tl = json.loads((root / "src" / "data" / "timeline.generated.json").read_text(encoding="utf-8"))[a.seq]
    if a.no_pitch:
        globals()["pitch"] = lambda x, sr=SR: np.full(len(frames_db(x)), np.nan)
    out = {"seq": a.seq, "tempo": tl.get("voiceTempo"), "lines": []}
    def find(rel: str) -> Path:
        if Path(rel).is_absolute():
            return Path(rel)
        p = root / "public" / rel
        if p.exists():
            return p
        # delivered productions keep their voice under projects/<EP>/voice (tempo copies under voice/_tempo)
        parts = Path(rel).parts
        sub = Path(*parts[parts.index("_tempo"):]) if "_tempo" in parts else Path(parts[-1])
        return root / "projects" / a.seq.upper() / "voice" / sub

    for ln in tl["lines"]:
        played = find(ln["audio"])
        src = find(ln.get("sourceAudio") or ln["audio"])
        mj = src.with_suffix(".json")
        meta = json.loads(mj.read_text(encoding="utf-8")) if mj.exists() else None
        text = (meta or {}).get("ttsText") or ln.get("speak") or ln["subtitle"]
        cer = hyp = None
        if asr is not None:
            b, cer, hyp = transcribe(played, text)
            meta = {**(meta or {}), "boundaries": b}
        r = {"id": ln["id"], "start": ln["start"], "text": text, "played": analyze_line(played, meta, text)}
        if cer is not None:
            r["played"]["cer"], r["played"]["asr"] = cer, hyp
            r["played"]["bounds"] = [{k: (round(v, 3) if isinstance(v, float) else v) for k, v in x.items()} for x in b]
        if src != played and src.exists():
            r["raw"] = analyze_line(src, meta, text)
        out["lines"].append(r)
    # between lines: end of speech of line i → start of speech of line i+1 on the timeline
    gaps = []
    L = out["lines"]
    for i in range(len(L) - 1 if not a.voice_dir else 0):
        p, q = L[i], L[i + 1]
        if "_speech" not in p["played"] or "_speech" not in q["played"]:
            continue
        end = p["start"] + p["played"]["_speech"][1]
        beg = q["start"] + q["played"]["_speech"][0]
        gaps.append({"after": p["id"], "gap": round(beg - end, 3), "sceneChange": p["id"].split("-")[1] != q["id"].split("-")[1]})
    out["gaps"] = gaps
    P = [l["played"] for l in L if "rate" in l["played"]]

    def spread(vals):
        v = np.array([x for x in vals if x is not None], dtype=float)
        return {"median": round(float(np.median(v)), 2), "cv": round(float(v.std() / v.mean()), 3) if len(v) > 1 and v.mean() else 0.0,
                "min": round(float(v.min()), 2), "max": round(float(v.max()), 2)} if len(v) else None

    ab = [(l["id"], p) for l in L for p in l["played"].get("pauses", []) if p["kind"] == "abnormal"]
    f0s = [p.get("f0med") for p in P if p.get("f0med")]
    st = [12 * np.log2(f / np.median(f0s)) for f in f0s] if f0s else []
    within = [g["gap"] for g in gaps if not g["sceneChange"]]
    out["summary"] = {
        "lines": len(L),
        "abnormalPauses": len(ab), "abnormalPauseList": [{"line": i, **p} for i, p in ab][:40],
        "expectedPauses": sum(1 for l in L for p in l["played"].get("pauses", []) if p["kind"] == "expected"),
        "clicks": sum(len(p.get("clicks", [])) for p in P), "clickLines": [l["id"] for l in L if l["played"].get("clicks")],
        "pitchJumps": sum(len(p.get("pitchJumps", [])) for p in P),
        "cer": spread([p.get("cer") for p in P]) if any(p.get("cer") is not None for p in P) else None,
        "linesCerOver0.1": sum(1 for p in P if (p.get("cer") or 0) > 0.1),
        "rate": spread([p["rate"] for p in P]), "loudness": spread([p["loud"] for p in P]),
        "pitchOffsetSemitones": {"maxAbs": round(float(np.max(np.abs(st))), 2) if st else None, "std": round(float(np.std(st)), 2) if st else None},
        "leadSilence": spread([p["lead"] for p in P]), "trailSilence": spread([p["trail"] for p in P]),
        "gapWithinScene": spread(within), "gapsUnder0.12s": sum(1 for g in within if g < 0.12), "gapsOver1.0s": sum(1 for g in within if g > 1.0),
    }
    if a.mix:
        x = load(Path(a.mix))
        db = frames_db(x)
        mask, _ = speech_mask(db)
        holes, mclicks = [], []
        for l in L:
            sp = l["played"].get("_speech")
            if not sp:
                continue
            s0, s1 = l["start"] + sp[0], l["start"] + sp[1]
            seg = mask[int(s0 / HOP): int(s1 / HOP)]
            for a0, b0 in runs(seg, False):
                if (b0 - a0) * HOP >= 0.18:
                    holes.append({"line": l["id"], "at": round(s0 + a0 * HOP, 2), "dur": round((b0 - a0) * HOP, 2)})
            mclicks += [round(s0 + c, 3) for c in clicks(x[int(s0 * SR): int(s1 * SR)])]
        out["mix"] = {"file": str(a.mix), "silencesInSpeech": len(holes), "silences": holes[:60], "clicks": len(mclicks), "clickTimes": mclicks[:60]}
    for l in L:
        for k in ("played", "raw"):
            if k in l:
                l[k].pop("_speech", None)
    s = out["summary"]
    print(f"{a.seq}: {s['lines']} lines, tempo {out['tempo'].get('tempo') if out['tempo'] else 1}")
    print(f"  pauses inside lines: {s['abnormalPauses']} abnormal (no punctuation), {s['expectedPauses']} after punctuation")
    for p in s["abnormalPauseList"][:12]:
        print(f"    {p['line']} @{p['at']}s {p['dur']}s")
    print(f"  clicks: {s['clicks']} in {len(s['clickLines'])} lines; pitch jumps > 7 st: {s['pitchJumps']}")
    if s.get("cer"):
        print(f"  CER {s['cer']}; lines with CER > 0.1: {s['linesCerOver0.1']}")
    print(f"  rate {s['rate']}  loudness {s['loudness']}  pitch offset {s['pitchOffsetSemitones']}")
    print(f"  lead silence {s['leadSilence']}  trail silence {s['trailSilence']}")
    print(f"  gap between lines (same scene) {s['gapWithinScene']}; < 0.12 s: {s['gapsUnder0.12s']}, > 1.0 s: {s['gapsOver1.0s']}")
    if "mix" in out:
        print(f"  final mix: {out['mix']['silencesInSpeech']} silences ≥ 0.18 s inside speech spans, {out['mix']['clicks']} clicks")
    if a.json:
        Path(a.json).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
