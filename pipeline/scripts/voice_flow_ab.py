"""Narration naturalness A/B (development tool, not shipped): synthesize the same narration lines under several
voice settings, exactly as generate_voiceover_cosy.py does (same model, seeds, pronunciation dictionary, prompt), and
keep the raw WAVs for listening and for voice_flow_check.py.

    python scripts/voice_flow_ab.py --cosy tools/CosyVoice --ref <reference.wav> --ref-text "<text>" \
        --narration src/data/narration.json --seq ep06 --lines 40 --out out/flow_ab --variants A,B,C,D

Variants:
  A  production today: fp16 weights (LLM + flow cast to half), full reference prompt
  B  fp32 weights (no half cast), full reference prompt
  C  fp16, reference prompt with its long pauses (> 0.25 s) shortened to 0.12 s (same words, same voice)
  D  fp32 + the shortened reference
Each variant writes <out>/<variant>/<line>.wav (24 kHz float) and timing.json (seconds, RTF, peak VRAM).
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import zlib
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
PROMPT_PREFIX = "You are a helpful assistant.<|endofprompt|>"


def load_lines(narr: Path, seq: str, n: int) -> list[dict]:
    d = json.loads(narr.read_text(encoding="utf-8-sig"))
    out = []
    for sc in d["sequences"][seq]["scenes"]:
        for ln in sc["lines"]:
            out.append({"id": ln["id"], "text": ln.get("speak") or ln["subtitle"], "pauseAfter": ln.get("pauseAfter")})
    return out[:n]


def shorten_pauses(wav: Path, dst: Path, max_pause: float = 0.12) -> float:
    import soundfile as sf
    from voice_flow_check import frames_db, speech_mask, runs, HOP
    x, sr = sf.read(str(wav), dtype="float32")
    if x.ndim > 1:
        x = x.mean(axis=1)
    db = frames_db(x, sr)
    m, _ = speech_mask(db)
    sp = runs(m, True)
    keep, cut = [], 0.0
    pos = 0
    first, last = sp[0][0], sp[-1][1]
    for a, b in runs(m[first:last], False):
        a, b = first + a, first + b
        if (b - a) * HOP > 0.25:
            s0 = int((a * HOP + max_pause / 2) * sr)
            s1 = int((b * HOP - max_pause / 2) * sr)
            keep.append(x[pos:s0])
            pos = s1
            cut += (s1 - s0) / sr
    keep.append(x[pos:])
    # short crossfades at the joins
    y = keep[0]
    f = int(0.01 * sr)
    for k in keep[1:]:
        if len(y) > f and len(k) > f:
            ramp = np.linspace(0, 1, f, dtype=np.float32)
            y = np.concatenate([y[:-f], y[-f:] * (1 - ramp) + k[:f] * ramp, k[f:]])
        else:
            y = np.concatenate([y, k])
    sf.write(str(dst), y, sr)
    return cut


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cosy", required=True)
    ap.add_argument("--ref", required=True)
    ap.add_argument("--ref-text", required=True)
    ap.add_argument("--narration", required=True)
    ap.add_argument("--seq", required=True)
    ap.add_argument("--lines", type=int, default=40)
    ap.add_argument("--out", required=True)
    ap.add_argument("--variants", default="A,B,C,D")
    ap.add_argument("--seed", type=int, default=1986)
    ap.add_argument("--lang", default="zh-TW")
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    cosy_dir = Path(a.cosy).resolve()
    sys.path.insert(0, str(cosy_dir))
    sys.path.insert(0, str(cosy_dir / "third_party" / "Matcha-TTS"))
    import torch
    import soundfile as sf
    from cosyvoice.cli.cosyvoice import AutoModel
    from pronunciation import PronunciationEngine
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    lines = load_lines(Path(a.narration), a.seq, a.lines)
    pron = PronunciationEngine(a.lang)
    for ln in lines:
        ln["tts"] = pron.apply(ln["text"])[0]
    (out / "lines.json").write_text(json.dumps(lines, ensure_ascii=False, indent=1), encoding="utf-8")
    short_ref = out / "reference_short.wav"
    if any(v in a.variants for v in "CD") and not short_ref.exists():
        cut = shorten_pauses(Path(a.ref), short_ref)
        print(f"reference: {cut:.2f} s of pauses removed → {short_ref}", flush=True)
    model_dir = cosy_dir / "pretrained_models" / "Fun-CosyVoice3-0.5B"
    for v in a.variants.split(","):
        fp32 = v in ("B", "D")
        ref = short_ref if v in ("C", "D") else Path(a.ref)
        vd = out / v
        vd.mkdir(exist_ok=True)
        torch.cuda.empty_cache()
        cosy = AutoModel(model_dir=str(model_dir), fp16=not fp32)
        if not fp32:
            cosy.model.llm.half()
            cosy.model.flow.half()
        torch.cuda.reset_peak_memory_stats()
        cosy.add_zero_shot_spk(PROMPT_PREFIX + a.ref_text, str(ref), "ab_ref")
        part = vd / "timing.part.json"
        timing = json.loads(part.read_text(encoding="utf-8")) if part.exists() else []
        if (vd / "timing.json").exists() and len(list(vd.glob("*.wav"))) >= len(lines):
            print(f"{v}: already complete", flush=True)
            continue
        for ln in lines:
            if (vd / f"{ln['id']}.wav").exists() and (vd / "timing.part.json").exists():
                continue  # resumed run: lines already synthesized (same seed) are kept
            torch.manual_seed(a.seed + zlib.crc32(ln["id"].encode("utf-8")) % 1_000_000)
            t0 = time.time()
            with torch.inference_mode():
                chunks = [o["tts_speech"] for o in cosy.inference_zero_shot(ln["tts"], "", "", zero_shot_spk_id="ab_ref", stream=False, speed=1.0)]
            w = torch.cat(chunks, dim=1).float().cpu()[0].numpy()
            el = time.time() - t0
            sf.write(str(vd / f"{ln['id']}.wav"), w, cosy.sample_rate)
            timing.append({"id": ln["id"], "sec": round(el, 2), "audio": round(len(w) / cosy.sample_rate, 2), "chunks": len(chunks)})
            (vd / "timing.part.json").write_text(json.dumps(timing), encoding="utf-8")
        peak = torch.cuda.max_memory_allocated() // 2**20 if torch.cuda.is_available() else None
        tot = sum(t["sec"] for t in timing)
        aud = sum(t["audio"] for t in timing)
        json.dump({"variant": v, "fp32": fp32, "reference": str(ref), "lines": timing, "rtf": round(tot / aud, 3), "peakVramMiB": peak},
                  open(vd / "timing.json", "w", encoding="utf-8"), indent=1)
        print(f"{v}: {len(lines)} lines, RTF {tot / aud:.3f}, peak VRAM {peak} MiB, multi-chunk lines {sum(1 for t in timing if t['chunks'] > 1)}", flush=True)
        del cosy
        torch.cuda.empty_cache()
    return 0


if __name__ == "__main__":
    sys.exit(main())
