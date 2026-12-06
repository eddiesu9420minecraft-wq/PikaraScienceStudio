"""驗收裁切後的配音：用 Whisper 重新聽寫每一句的複本，確認第一個字、最後一個字都還在，整句也沒有變差。

    <CosyVoice venv python> scripts/voice_trim_verify.py --seq ep20 --voice-dir public/assets/audio/voiceover_cosy_cn
                                                     [--src src_cn] [--name ep20_cn] [--cc t2s]

對每一句：聽寫「原始 .mp3」與「_flow 複本」，各自與旁白文字比對（繁簡字形與數字寫法不算錯，scripts/asr_norm.py）。
判定：
  ✗ 複本的錯誤率比原始檔高出 0.10 以上，或複本聽不到句首／句尾的字而原始檔聽得到 → 可能切到字
  ✓ 其餘（原始檔本來就聽錯的字不算裁切的問題）
輸出 out/voice_trim/<name>/verify.json、verify.md。GPU 被佔用時設 PIKARA_ASR_DEVICE=cpu。
"""
from __future__ import annotations

import argparse
import os as _os

_os.environ.setdefault("KMP_DUPLICATE_LIB_OK", "TRUE")  # numpy 與 PyTorch 各帶一份 OpenMP（與 tts_profile.py 相同的處理）
import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).parent))
from asr_norm import fold, norm_cer  # noqa: E402
from voice_flow import flow_path  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8")
PUNCT = re.compile(r"[\s，。、！？；：,.!?;:…—–\-「」『』（）()\"“”'’·]+")


def norm(s: str) -> str:
    return PUNCT.sub("", s).lower()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seq", required=True)
    ap.add_argument("--src", default="src")
    ap.add_argument("--voice-dir", default=None)
    ap.add_argument("--name", default=None)
    ap.add_argument("--cc", default=None, help="OpenCC 設定：繁體 s2twp（預設）、簡體 t2s")
    a = ap.parse_args()
    cn = a.src.rstrip("/").endswith("src_cn")
    vdir = ROOT / (a.voice_dir or ("public/assets/audio/voiceover_cosy_cn" if cn else "public/assets/audio/voiceover_cosy")) / a.seq
    name = a.name or a.seq
    nar = json.loads((ROOT / a.src / "data" / "narration.json").read_text(encoding="utf-8"))["sequences"][a.seq]
    lines = [ln for sc in nar["scenes"] for ln in sc["lines"]]

    from faster_whisper import WhisperModel
    import opencc
    model_dir = ROOT / "tools" / "CosyVoice" / "pretrained_models" / "whisper" / os.environ.get("PIKARA_ASR_MODEL", "large-v3-turbo")
    dev = os.environ.get("PIKARA_ASR_DEVICE", "cuda")
    if dev == "cuda":
        try:
            import torch
            if not torch.cuda.is_available():
                dev = "cpu"
        except Exception:  # noqa: BLE001
            dev = "cpu"
    asr = None
    for d, ct in ((dev, "float16"), ("cpu", "int8")):
        try:
            asr = WhisperModel(str(model_dir), device=d, compute_type=ct, cpu_threads=8)
            print(f"ASR：{model_dir.name} {d} {ct}", flush=True)
            break
        except Exception as e:  # noqa: BLE001
            print(f"  ASR {d}/{ct} 無法使用：{e}", flush=True)
    if asr is None:
        return 2
    cc = opencc.OpenCC(a.cc or ("t2s" if cn else "s2twp"))

    def hear(p: Path) -> str:
        segs, _ = asr.transcribe(str(p), language="zh", beam_size=5, vad_filter=False, condition_on_previous_text=False)
        return norm(cc.convert("".join(s.text for s in segs)))

    rows, bad, notes = [], [], []
    for i, ln in enumerate(lines):
        mp3 = vdir / f"{ln['id']}.mp3"
        cp = flow_path(mp3)
        if not (mp3.exists() and cp.exists()):
            continue
        target = norm(ln.get("speak") or ln["subtitle"])
        h0, h1 = hear(mp3), hear(cp)
        c0, c1 = norm_cer(target, h0), norm_cer(target, h1)
        ft, f0, f1 = fold(target), fold(h0), fold(h1)
        # 句首／句尾兩個字是否聽得到（各取兩個字，容許位置差一個字）
        head = lambda h: bool(ft[:2]) and ft[:2] in h[:4]  # noqa: E731
        tail = lambda h: bool(ft[-2:]) and ft[-2:] in h[-4:]  # noqa: E731
        r = {"id": ln["id"], "text": ln["subtitle"], "original": h0, "trimmed": h1, "cerOriginal": round(c0, 3), "cerTrimmed": round(c1, 3),
             "headOriginal": head(f0), "headTrimmed": head(f1), "tailOriginal": tail(f0), "tailTrimmed": tail(f1)}
        why = []
        if c1 > c0 + 0.10:
            why.append(f"錯誤率 {c0:.2f} → {c1:.2f}")
        if r["headOriginal"] and not r["headTrimmed"]:
            why.append("句首的字聽不到了")
        if r["tailOriginal"] and not r["tailTrimmed"]:
            why.append("句尾的字聽不到了")
        if why:
            # 是真的切到字，還是 Whisper 對「一開頭就是語音」的檔案比較不準？在複本前面補 0.3 秒數位靜音再聽一次：
            # 補了靜音就聽對 → 聲音本身是完整的（時間軸上每一句前面本來就有間隔），不算問題，只記錄下來
            import subprocess
            import tempfile
            with tempfile.TemporaryDirectory() as td:
                padded = Path(td) / "p.wav"
                subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-y", "-i", str(cp), "-af", "adelay=300:all=1,apad=pad_dur=0.3", str(padded)], check=True, capture_output=True)
                h2 = hear(padded)
            c2, f2 = norm_cer(target, h2), fold(h2)
            r["padded"] = h2
            r["cerPadded"] = round(c2, 3)
            if c2 <= c0 + 0.10 and (head(f2) or not r["headOriginal"]) and (tail(f2) or not r["tailOriginal"]):
                r["note"] = "；".join(why) + "；前後補 0.3 秒靜音後聽寫正確"
                notes.append(r)
            else:
                r["problem"] = "；".join(why)
                bad.append(r)
        rows.append(r)
        if (i + 1) % 20 == 0:
            print(f"  {i + 1}/{len(lines)}", flush=True)
    n = len(rows)
    same = sum(1 for r in rows if r["original"] == r["trimmed"])
    better = sum(1 for r in rows if r["cerTrimmed"] < r["cerOriginal"] - 1e-9)
    worse = sum(1 for r in rows if r["cerTrimmed"] > r["cerOriginal"] + 1e-9)
    mean = lambda k: round(sum(r[k] for r in rows) / max(1, n), 4)  # noqa: E731
    res = {"name": name, "lines": n, "identicalTranscripts": same, "cerBetter": better, "cerWorse": worse, "meanCerOriginal": mean("cerOriginal"), "meanCerTrimmed": mean("cerTrimmed"),
           "headHeardOriginal": sum(r["headOriginal"] for r in rows), "headHeardTrimmed": sum(r["headTrimmed"] for r in rows),
           "tailHeardOriginal": sum(r["tailOriginal"] for r in rows), "tailHeardTrimmed": sum(r["tailTrimmed"] for r in rows), "problems": bad, "notes": notes, "rows": rows}
    out = ROOT / "out" / "voice_trim" / name
    out.mkdir(parents=True, exist_ok=True)
    (out / "verify.json").write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    md = [f"# 裁切後聽寫驗收：{name}", "", f"- {n} 句；聽寫結果與原始檔完全相同 {same} 句；錯誤率變好 {better} 句、變差 {worse} 句",
          f"- 平均錯誤率：原始 {res['meanCerOriginal']} → 裁切後 {res['meanCerTrimmed']}",
          f"- 聽得到句首兩個字：原始 {res['headHeardOriginal']}／{n} → 裁切後 {res['headHeardTrimmed']}／{n}",
          f"- 聽得到句尾兩個字：原始 {res['tailHeardOriginal']}／{n} → 裁切後 {res['tailHeardTrimmed']}／{n}", "",
          "## 可能切到字的句子", ""] + ([f"- ✗ {r['id']}（{r['problem']}）：「{r['text']}」→ 原始「{r['original']}」／裁切後「{r['trimmed']}」" for r in bad] or ["- ✓ 沒有"]) + (
        ["", "## 只在「檔案一開頭就是語音」時聽寫不同的句子（補靜音後正確，聲音完整）", ""] + [f"- {r['id']}（{r['note']}）：原始「{r['original']}」／裁切後「{r['trimmed']}」／補靜音「{r['padded']}」" for r in notes] if notes else [])
    (out / "verify.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print("\n".join(md[2:6]))
    print(f"[{name}] {'✓ 沒有句子被切到字' if not bad else '✗ ' + str(len(bad)) + ' 句需要檢查'} → {(out / 'verify.md').relative_to(ROOT).as_posix()}")
    for r in bad[:10]:
        print(f"   ✗ {r['id']}：{r['problem']}｜原始「{r['original']}」｜裁切後「{r['trimmed']}」")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
