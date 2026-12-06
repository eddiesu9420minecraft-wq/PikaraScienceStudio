"""Before / after narration for listening (development tool, not shipped).

    python scripts/voice_flow_listen.py --ab out/flow_ab --variant A --out out/flow_listen [--variant-after D]

Places the lines of one voice_flow_ab.py variant one after another exactly as build_timeline.py does
(start of the next line = start + clip length + pauseAfter; default pauseAfter 0.38 s), twice:
  before.wav — the raw CosyVoice clips (what Studio plays today)
  after.wav  — the same clips through voice_flow.process() (or another variant's clips through it with
               --variant-after), i.e. what Studio plays with the narration-flow copies
and writes before.mp4 / after.mp4 (1080p, still frame with the line text as subtitles burned in, AAC) so the two can
be compared in any player. Loudness is normalised the same way for both (EBU R128, -16 LUFS), like mix_audio.py.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import soundfile as sf

sys.path.insert(0, str(Path(__file__).resolve().parent))
from voice_flow import process  # noqa: E402

SR = 24000


def place(clips: list[tuple[np.ndarray, float]], lead_in: float = 0.5) -> tuple[np.ndarray, list[tuple[float, float]]]:
    t = lead_in
    spans = []
    for x, pause in clips:
        spans.append((t, t + len(x) / SR))
        t += len(x) / SR + pause
    out = np.zeros(int((t + 0.5) * SR), dtype=np.float32)
    for (s, _), (x, _) in zip(spans, clips):
        i = int(s * SR)
        out[i:i + len(x)] += x
    return out, spans


def srt(spans, texts, path: Path):
    def ts(t):
        h, m = int(t // 3600), int(t % 3600 // 60)
        return f"{h:02d}:{m:02d}:{t % 60:06.3f}".replace(".", ",")
    path.write_text("".join(f"{i + 1}\n{ts(a)} --> {ts(b)}\n{t}\n\n" for i, ((a, b), t) in enumerate(zip(spans, texts))), encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ab", required=True)
    ap.add_argument("--variant", default="A")
    ap.add_argument("--variant-after")
    ap.add_argument("--out", required=True)
    ap.add_argument("--lines", type=int, default=0)
    a = ap.parse_args()
    ab, out = Path(a.ab), Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    lines = json.loads((ab / "lines.json").read_text(encoding="utf-8"))
    if a.lines:
        lines = lines[: a.lines]
    scores = {}
    for name in (a.variant, a.variant_after or a.variant):
        p = Path(a.ab).parent / f"{Path(a.ab).name}-{name}.json"
        if p.exists():
            scores[name] = {l["id"]: l for l in json.loads(p.read_text(encoding="utf-8"))["lines"]}
    before, after = [], []
    for ln in lines:
        pause = ln.get("pauseAfter") or 0.38
        x, sr = sf.read(str(ab / a.variant / f"{ln['id']}.wav"), dtype="float32")
        before.append((x, pause))
        src = a.variant_after or a.variant
        y, _ = sf.read(str(ab / src / f"{ln['id']}.wav"), dtype="float32")
        # word boundaries from the Whisper scoring run (voice_flow_check --wav-dir --asr --json), when available
        b = []
        rec = scores.get(src, {}).get(ln["id"])
        if rec and rec.get("played", {}).get("bounds"):
            b = rec["played"]["bounds"]
        z, _, _ = process(y, SR, b, ln.get("tts") or ln["text"])
        after.append((z, pause))
    texts = [ln["text"] for ln in lines]
    for name, clips in (("before", before), ("after", after)):
        x, spans = place(clips)
        wav = out / f"{name}.wav"
        sf.write(str(wav), x, SR)
        norm = out / f"{name}.norm.wav"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(wav), "-af", "loudnorm=I=-16:TP=-1.5:LRA=11", "-ar", "48000", str(norm)], check=True)
        norm.replace(wav)
        s = out / f"{name}.srt"
        srt(spans, texts, s)
        dur = len(x) / SR
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"color=c=0x101522:s=1920x1080:d={dur:.2f}", "-i", str(wav),
                        "-vf", f"subtitles={s.name}:force_style='FontName=Microsoft JhengHei,FontSize=28,PrimaryColour=&HFFFFFF&'",
                        "-c:v", "libx264", "-preset", "veryfast", "-crf", "28", "-c:a", "aac", "-b:a", "192k", "-shortest", f"{name}.mp4"],
                       check=True, cwd=out)
        print(f"{name}: {dur:.1f} s → {out / (name + '.wav')}, {out / (name + '.mp4')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
