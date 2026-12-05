"""BGM A/B/C 對照：同一段畫面、同一份配音與音效，只換背景音樂，各自重新混音（不重新渲染）。

    py -3.11 scripts/bgm_abc.py --video out/TEST040_v040_trim.mp4 --stems out/bgm_abc/A_stems --c-bgm out/bgm_abc/C_bgm.wav
                                --start 30 --dur 60 --out out/bgm_abc

  A：目前的配樂（stems/bgm.wav）  B：沒有配樂  C：另一條配樂軌（例如紀錄片風格）
三個版本用完全相同的處理：旁白＋配樂＋音效＋環境音相加 → 兩段式 loudnorm 到 -16 LUFS、真峰值 ≤ -1.5 dBTP。
畫面直接複製（-c:v copy，不重新編碼），所以三支影片的畫面逐位元相同。
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.stdout.reconfigure(encoding="utf-8")


def ff(args: list[str]) -> str:
    r = subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", "-y", *args], capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        raise SystemExit(r.stderr[-2000:])
    return r.stderr


def measure(path: Path) -> dict:
    e = ff(["-i", str(path), "-af", "loudnorm=I=-16:TP=-1.5:LRA=11:print_format=json", "-f", "null", "-"])
    return json.loads(re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", e, re.S).group(0))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--video", required=True)
    ap.add_argument("--stems", required=True)
    ap.add_argument("--c-bgm", required=True)
    ap.add_argument("--start", type=float, default=30.0)
    ap.add_argument("--dur", type=float, default=60.0)
    ap.add_argument("--out", default="out/bgm_abc")
    a = ap.parse_args()
    out = ROOT / a.out
    out.mkdir(parents=True, exist_ok=True)
    st = ROOT / a.stems
    seg = ["-ss", f"{a.start:.3f}", "-t", f"{a.dur:.3f}"]
    variants = {"A_目前配樂": st / "bgm.wav", "B_無配樂": None, "C_科技電子配樂": ROOT / a.c_bgm}
    report = {}
    for name, bgm in variants.items():
        ins = [*seg, "-i", str(st / "voice.wav"), *seg, "-i", str(st / "sfx.wav"), *seg, "-i", str(st / "ambience.wav")]
        n = 3
        if bgm is not None:
            ins += [*seg, "-i", str(bgm)]
            n = 4
        mix = out / f"{name}.wav"
        ff([*ins, "-filter_complex", "".join(f"[{i}:a]" for i in range(n)) + f"amix=inputs={n}:normalize=0:duration=first[m]", "-map", "[m]", "-c:a", "pcm_s24le", str(out / "_sum.wav")])
        m = measure(out / "_sum.wav")
        af = (f"loudnorm=I=-16:TP=-1.5:LRA=11:measured_I={m['input_i']}:measured_TP={m['input_tp']}:measured_LRA={m['input_lra']}:"
              f"measured_thresh={m['input_thresh']}:offset={m['target_offset']}:linear=true,aresample=48000")
        ff(["-i", str(out / "_sum.wav"), "-af", af, "-c:a", "pcm_s24le", str(mix)])
        mp4 = out / f"{name}.mp4"
        ff([*seg, "-i", str(ROOT / a.video), "-i", str(mix), "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-c:a", "aac", "-b:a", "320k", "-shortest", "-movflags", "+faststart", str(mp4)])
        fin = measure(mix)
        report[name] = {"video": mp4.relative_to(ROOT).as_posix(), "lufs": round(float(fin["input_i"]), 1), "truePeak": round(float(fin["input_tp"]), 1)}
        print(f"  {name}：{mp4.relative_to(ROOT).as_posix()}  {report[name]['lufs']} LUFS，真峰值 {report[name]['truePeak']} dBTP")
    (out / "_sum.wav").unlink(missing_ok=True)
    (out / "abc.json").write_text(json.dumps({"start": a.start, "duration": a.dur, "variants": report}, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
