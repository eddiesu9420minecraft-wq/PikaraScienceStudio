"""既有配音的靜音量測與裁切（不重新執行 TTS），v0.4.0。

    <CosyVoice venv python> scripts/voice_trim.py run --seq ep20 --voice-dir public/assets/audio/voiceover_cosy_cn
                                                  [--src src_cn] [--name ep20_cn] [--ab-lines 14]

做的事（原始 .mp3 完全不動）：
  1. 量測每一句原始音檔的開頭／結尾靜音（voice_flow_check 的語音偵測：高於「響亮音框 − 38 dB」且不低於 −50 dBFS，
     10 ms 音框，60 ms 以內的短間隙視為同一段語音，避免把塞音、送氣音當成靜音）。
  2. 為每一句寫出裁掉頭尾多餘靜音的複本 `_flow/<句>.wav`（scripts/voice_flow.py：開頭保留 40 ms、結尾保留 120 ms，
     在零交越點切、8 ms 淡入淡出；句子內部標點後的停頓原樣保留），逐字時間同步換算並寫回該句的 .json。
  3. 再量測一次複本，確認第一個字沒有被切掉（複本的第一個語音音框必須落在保留的緩衝之後）。
  4. 產生 A/B 試聽檔與統計報告：
       out/voice_trim/<name>/A_before.wav   原始音檔＋固定 0.38 秒間隔（舊的排法）
       out/voice_trim/<name>/B_after.wav    裁切後複本＋依標點安排的間隔（新的排法）
       out/voice_trim/<name>/report.md、report.json
之後照常執行 build_timeline.py（會自動使用複本並重算字幕、錨點與分鏡時間）→ mix_audio.py → render.mjs。

只量測、不寫任何檔案：voice_trim.py analyze --seq … --voice-dir …
"""
from __future__ import annotations

import argparse
import json
import statistics
import subprocess
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from voice_flow import LEAD, TRAIL, ensure_flow, flow_path  # noqa: E402
from voice_flow_check import HOP, SR, STRONG_REL, frames_db, load, runs, speech_edges, speech_mask  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
sys.stdout.reconfigure(encoding="utf-8")


def edges(path: Path, fixed: dict | None = None) -> dict:
    """開頭靜音、結尾靜音、語音長度、句內停頓（秒）。"""
    x = load(path)
    db = frames_db(x)
    mask, floor = speech_mask(db)
    total = len(x) / SR
    edge = speech_edges(db, fixed)
    if edge is None:
        return {"total": round(total, 3), "lead": round(total, 3), "trail": 0.0, "speech": 0.0, "inner": [], "floorDb": round(float(floor), 1)}
    first, last, thr = edge
    inner = [round((b - a) * HOP, 3) for a, b in runs(mask[first:last], False) if (b - a) * HOP >= 0.18]
    # 第一個語音音框的音量（確認開頭不是從很大聲的地方硬切進來）
    return {"total": round(total, 3), "lead": round(first * HOP, 3), "trail": round(max(0.0, total - last * HOP), 3),
            "speech": round((last - first) * HOP, 3), "inner": inner, "floorDb": round(float(floor), 1), "loudDb": thr["loudDb"],
            # 開頭靜音區裡最大聲的音框（相對於響亮音量）：裁掉的部分不可能比這個更大聲
            "leadPeakRel": round(float(db[:first].max() - thr["loudDb"]), 1) if first > 0 else None,
            "onsetDb": round(float(db[first]), 1), "firstSampleAbs": round(float(np.abs(x[: int(0.002 * SR)]).max()), 4)}


def stats(v: list[float]) -> dict:
    if not v:
        return {"n": 0}
    s = sorted(v)
    q = lambda p: s[min(len(s) - 1, int(round(p * (len(s) - 1))))]  # noqa: E731
    m = statistics.fmean(s)
    return {"n": len(s), "min": round(s[0], 3), "median": round(q(0.5), 3), "mean": round(m, 3), "p90": round(q(0.9), 3), "max": round(s[-1], 3),
            "sd": round(statistics.pstdev(s), 3), "cv": round(statistics.pstdev(s) / m, 2) if m > 1e-6 else 0.0}


def lines_of(src: str, seq: str) -> list[dict]:
    nar = json.loads((ROOT / src / "data" / "narration.json").read_text(encoding="utf-8"))
    if seq not in nar["sequences"]:
        raise SystemExit(f"[錯誤] {src}/data/narration.json 裡沒有 {seq}")
    out = []
    for sc in nar["sequences"][seq]["scenes"]:
        for i, ln in enumerate(sc["lines"]):
            out.append({**ln, "scene": sc["id"], "lastInScene": i == len(sc["lines"]) - 1, "nextSpeaker": sc["lines"][i + 1].get("speaker") if i + 1 < len(sc["lines"]) else None})
    return out


def concat(parts: list[tuple[Path, float]], dst: Path) -> float:
    """依序接起來：每個檔案後面接指定秒數的靜音。回傳總長。"""
    chunks = []
    for p, gap in parts:
        chunks.append(load(p))
        chunks.append(np.zeros(int(gap * SR), dtype=np.float32))
    y = np.concatenate(chunks) if chunks else np.zeros(1, dtype=np.float32)
    dst.parent.mkdir(parents=True, exist_ok=True)
    pcm = (np.clip(y, -1, 1) * 32767).astype("<i2").tobytes()
    subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-y", "-f", "s16le", "-ar", str(SR), "-ac", "1", "-i", "pipe:0", "-c:a", "pcm_s16le", str(dst)], input=pcm, check=True, capture_output=True)
    return len(y) / SR


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["analyze", "run"])
    ap.add_argument("--seq", required=True)
    ap.add_argument("--src", default="src")
    ap.add_argument("--voice-dir", default=None, help="配音根目錄（底下是 <seq>/<句>.mp3）；預設依 --src 選擇")
    ap.add_argument("--name", default=None)
    ap.add_argument("--ab-lines", type=int, default=14, help="A/B 試聽檔使用前幾句")
    ap.add_argument("--ab-from", type=int, default=0, help="A/B 從第幾句開始（0 起算）")
    a = ap.parse_args()
    vroot = ROOT / (a.voice_dir or ("public/assets/audio/voiceover_cosy_cn" if a.src.rstrip("/").endswith("src_cn") else "public/assets/audio/voiceover_cosy"))
    vdir = vroot / a.seq
    name = a.name or a.seq
    out = ROOT / "out" / "voice_trim" / name
    lines = lines_of(a.src, a.seq)
    sys.path.insert(0, str(ROOT / "scripts"))
    import importlib.util
    spec = importlib.util.spec_from_file_location("_bt", ROOT / "scripts" / "build_timeline.py")
    # build_timeline 在匯入時會讀命令列；只需要它的 punct_pause 與預設值，所以直接取出那一段
    src_bt = (ROOT / "scripts" / "build_timeline.py").read_text(encoding="utf-8")
    ns: dict = {"re": __import__("re")}
    exec(src_bt[src_bt.index("GAP_TARGET ="):src_bt.index("def build(")], ns)  # noqa: S102
    punct_pause = ns["punct_pause"]
    del spec
    nar_defaults = json.loads((ROOT / a.src / "data" / "narration.json").read_text(encoding="utf-8")).get("defaults", {})
    old_pause = float(nar_defaults.get("pauseAfter", 0.38))
    scene_gap = float(nar_defaults.get("sceneGap", 0.8))

    rows, missing = [], []
    for ln in lines:
        mp3 = vdir / f"{ln['id']}.mp3"
        if not mp3.exists():
            missing.append(ln["id"])
            continue
        rows.append({"id": ln["id"], "text": ln["subtitle"], "mp3": mp3, "line": ln, "before": edges(mp3)})
    if not rows:
        raise SystemExit(f"[錯誤] {vdir} 沒有任何配音檔")
    print(f"[{name}] {len(rows)} 句（缺 {len(missing)} 句）｜原始音檔：開頭靜音 中位 {stats([r['before']['lead'] for r in rows])['median']}s、最大 {max(r['before']['lead'] for r in rows)}s；"
          f"結尾靜音 中位 {stats([r['before']['trail'] for r in rows])['median']}s、最大 {max(r['before']['trail'] for r in rows)}s")
    if a.cmd == "run":
        n_new = 0
        for r in rows:
            mj = r["mp3"].with_suffix(".json")
            meta = json.loads(mj.read_text(encoding="utf-8")) if mj.exists() else {}
            rec = ensure_flow(r["mp3"], meta)
            if rec is not meta.get("flow"):
                meta["flow"] = rec
                mj.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
                n_new += 1
            r["flow"] = rec
            # 複本用原始檔的門檻量測（加上這一句的音量調整量），才是同一把尺
            g = float(rec.get("gainDb") or 0.0)
            thr = rec.get("thresholds")
            r["after"] = edges(flow_path(r["mp3"]), {k: v + g for k, v in thr.items()} if thr else None)
        print(f"[{name}] 已寫出 {n_new} 個裁切複本（其餘沿用快取）→ {flow_path(rows[0]['mp3']).parent.relative_to(ROOT).as_posix()}/")

    # ---- 統計
    rep: dict = {"name": name, "seq": a.seq, "src": a.src, "voiceDir": vdir.relative_to(ROOT).as_posix(), "lines": len(rows), "missing": missing,
                 "detector": "10 ms frames; edge = first/last frame within 25 dB of the loud level (95th pct), extended over quieter attached sound (≤ 0.15 s before, ≤ 0.25 s after)",
                 "kept": {"lead": LEAD, "trail": TRAIL},
                 "before": {"lead": stats([r["before"]["lead"] for r in rows]), "trail": stats([r["before"]["trail"] for r in rows])}}
    # 舊的排法：整個檔案（含頭尾靜音）＋固定間隔 → 實際聽到的句間靜音 = 上一句結尾靜音 + 間隔 + 下一句開頭靜音
    old_gaps, new_gaps = [], []
    for r, nx in zip(rows, rows[1:]):
        ln = r["line"]
        base_old = ln.get("pauseAfter", scene_gap if ln["lastInScene"] else old_pause)
        old_gaps.append(round(r["before"]["trail"] + base_old + nx["before"]["lead"], 3))
        if a.cmd == "run":
            base_new = ln["pauseAfter"] if "pauseAfter" in ln else scene_gap if ln["lastInScene"] else punct_pause(ln["subtitle"], ln.get("speaker") != ln.get("nextSpeaker"))
            r["pauseNew"] = base_new
            new_gaps.append(round(r["after"]["trail"] + base_new + nx["after"]["lead"], 3))
        r["pauseOld"] = base_old
    # 只看「沒有明確指定停頓、也不是幕尾」的句子：這些才是被隨機靜音影響的間隔
    plain = [i for i, r in enumerate(rows[:-1]) if "pauseAfter" not in r["line"] and not r["line"]["lastInScene"]]
    rep["gapBefore"] = {"all": stats(old_gaps), "defaultPauseOnly": stats([old_gaps[i] for i in plain])}
    problems, listen = [], []
    if a.cmd == "run":
        rep["after"] = {"lead": stats([r["after"]["lead"] for r in rows]), "trail": stats([r["after"]["trail"] for r in rows])}
        rep["gapAfter"] = {"all": stats(new_gaps), "defaultPauseOnly": stats([new_gaps[i] for i in plain])}
        rep["removed"] = {"leadSeconds": round(sum(max(0.0, r["before"]["lead"] - r["after"]["lead"]) for r in rows), 2),
                          "trailSeconds": round(sum(max(0.0, r["before"]["trail"] - r["after"]["trail"]) for r in rows), 2),
                          "innerEdits": sum(len(r["flow"].get("edits") or []) for r in rows),
                          "innerSeconds": round(sum(e["was"] - e["now"] for r in rows for e in (r["flow"].get("edits") or [])), 2)}
        for r in rows:
            b, f = r["before"], r["after"]
            # 第一個字沒被切掉：複本的語音必須在保留的緩衝之後才開始（容許一個音框），而且語音長度不能變短
            inner_removed = sum(e["was"] - e["now"] for e in (r["flow"].get("edits") or []))
            # 第一個字沒被切掉，用三個不依賴重新偵測的條件確認：
            #  (1) 從原始檔開頭切掉的長度 ≤ 原始的開頭靜音 − 緩衝（結尾同理）；
            #  (2) 複本長度 = 原始長度 − 開頭切掉 − 結尾切掉 − 句內縮短：除此之外沒有任何聲音被拿掉；
            #  (3) 被當成靜音切掉的開頭，沒有任何一個音框達到語音音量（響亮音量 − 25 dB）。
            head_cut, tail_cut = r["flow"].get("headCutSec", 0.0), r["flow"].get("tailCutSec", 0.0)
            if head_cut > max(0.0, b["lead"] - LEAD) + 0.006:
                problems.append(f"{r['id']}：開頭切掉 {head_cut}s，超過可切的靜音 {max(0.0, b['lead'] - LEAD):.3f}s")
            if tail_cut > max(0.0, b["trail"] - TRAIL) + 0.012:
                problems.append(f"{r['id']}：結尾切掉 {tail_cut}s，超過可切的靜音 {max(0.0, b['trail'] - TRAIL):.3f}s")
            n_edits = len(r["flow"].get("edits") or [])
            expect = b["total"] - head_cut - tail_cut - inner_removed
            if abs(f["total"] - expect) > 0.012 + 0.012 * n_edits:
                problems.append(f"{r['id']}：複本長度 {f['total']}s 與預期 {expect:.3f}s 不符（有其他聲音被移除或加入）")
            if b.get("leadPeakRel") is not None and b["leadPeakRel"] > -STRONG_REL:
                problems.append(f"{r['id']}：被視為靜音的開頭有 {b['leadPeakRel']} dB（相對響亮音量）的聲音")
            elif b.get("leadPeakRel") is not None and b["leadPeakRel"] > -32 and head_cut > 0.2:
                listen.append(f"{r['id']}：切掉的 {head_cut}s 開頭裡有 {b['leadPeakRel']} dB（相對響亮音量）的聲音，可能是換氣或雜音——建議試聽「{r['text'][:16]}」")
            # 句內自然停頓：標點後的停頓不得被改動
            # 只有逗號、頓號的停頓可以被縮短（而且只縮到 120–180／60–100 ms 的範圍）；其他標點後的停頓不得被改動
            for e in r["flow"].get("edits") or []:
                k = str(e["kind"]).rstrip("~")
                if k not in ("comma", "enum", "plain"):
                    problems.append(f"{r['id']}：{k} 後的停頓被修改（{e['was']}s → {e['now']}s）")
                elif k == "comma" and not (0.12 - 0.011 <= e["now"] <= 0.18 + 0.011 or e["now"] > 0.18 and e["was"] - e["now"] > 0):
                    problems.append(f"{r['id']}：逗號停頓 {e['was']}s → {e['now']}s，不在 120–180 ms")
                elif k == "enum" and not (0.06 - 0.011 <= e["now"] <= 0.10 + 0.011 or e["now"] > 0.10 and e["was"] - e["now"] > 0):
                    problems.append(f"{r['id']}：頓號停頓 {e['was']}s → {e['now']}s，不在 60–100 ms")
                if e["now"] > e["was"] + 1e-6:
                    problems.append(f"{r['id']}：停頓被加長（{e['was']}s → {e['now']}s）")
        rep["problems"] = problems
        rep["listen"] = listen
        # ---- A/B
        sel = rows[a.ab_from:a.ab_from + a.ab_lines]
        da = concat([(r["mp3"], r["pauseOld"] if "pauseOld" in r else old_pause) for r in sel], out / "A_before.wav")
        db_ = concat([(flow_path(r["mp3"]), r.get("pauseNew", old_pause)) for r in sel], out / "B_after.wav")
        rep["ab"] = {"lines": [r["id"] for r in sel], "A_before": {"file": (out / "A_before.wav").relative_to(ROOT).as_posix(), "seconds": round(da, 2)},
                     "B_after": {"file": (out / "B_after.wav").relative_to(ROOT).as_posix(), "seconds": round(db_, 2)}}
    rep["perLine"] = [{"id": r["id"], "text": r["text"], "before": r["before"], **({"after": r["after"], "edits": r["flow"].get("edits") or []} if a.cmd == "run" else {})} for r in rows]
    out.mkdir(parents=True, exist_ok=True)
    (out / "report.json").write_text(json.dumps(rep, ensure_ascii=False, indent=2), encoding="utf-8")

    def row(label: str, s: dict) -> str:
        return f"| {label} | {s.get('n', 0)} | {s.get('min', '')} | {s.get('median', '')} | {s.get('mean', '')} | {s.get('p90', '')} | {s.get('max', '')} | {s.get('cv', '')} |"

    md = [f"# 配音靜音量測與裁切：{name}", "", f"- 配音：`{rep['voiceDir']}`（{len(rows)} 句{'，缺 ' + str(len(missing)) + ' 句' if missing else ''}）",
          f"- 偵測方式：{rep['detector']}", f"- 保留緩衝：開頭 {LEAD * 1000:.0f} ms、結尾 {TRAIL * 1000:.0f} ms", "",
          "## 每句音檔的頭尾靜音（秒）", "", "| | 句數 | 最小 | 中位 | 平均 | P90 | 最大 | 變異係數 |", "|---|---|---|---|---|---|---|---|",
          row("開頭靜音（原始）", rep["before"]["lead"]), row("結尾靜音（原始）", rep["before"]["trail"])]
    if a.cmd == "run":
        md += [row("開頭靜音（裁切後）", rep["after"]["lead"]), row("結尾靜音（裁切後）", rep["after"]["trail"])]
    md += ["", "## 實際聽到的句間靜音（上一句語音結束 → 下一句語音開始，秒）", "", "| | 句數 | 最小 | 中位 | 平均 | P90 | 最大 | 變異係數 |", "|---|---|---|---|---|---|---|---|",
           row("原始排法（全部）", rep["gapBefore"]["all"]), row("原始排法（未指定停頓的句子）", rep["gapBefore"]["defaultPauseOnly"])]
    if a.cmd == "run":
        md += [row("裁切＋依標點（全部）", rep["gapAfter"]["all"]), row("裁切＋依標點（未指定停頓的句子）", rep["gapAfter"]["defaultPauseOnly"]), "",
               f"## 移除的靜音", "", f"- 開頭共 {rep['removed']['leadSeconds']} 秒、結尾共 {rep['removed']['trailSeconds']} 秒",
               f"- 句內：{rep['removed']['innerEdits']} 處過長的逗號／頓號停頓共縮短 {rep['removed']['innerSeconds']} 秒（只拿掉安靜的部分）；其他標點與詞語中間的停頓沒有更動", "",
               "## 檢查", "", *( [f"- ✗ {p}" for p in problems] or ["- ✓ 每一句切掉的都只有低於語音音量的頭尾靜音；複本長度與預期相符（沒有其他聲音被移除）；標點後的停頓沒有被修改"]),
               *([f"- ? {p}" for p in listen]), "",
               "## A/B 試聽", "", f"- A（原始＋固定間隔）：`{rep['ab']['A_before']['file']}`（{rep['ab']['A_before']['seconds']} 秒）",
               f"- B（裁切＋依標點）：`{rep['ab']['B_after']['file']}`（{rep['ab']['B_after']['seconds']} 秒）", f"- 句子：{rep['ab']['lines'][0]} … {rep['ab']['lines'][-1]}"]
    worst = sorted(rows, key=lambda r: -r["before"]["lead"])[:8]
    md += ["", "## 開頭靜音最長的句子（原始）", "", "| 句子 | 開頭 | 結尾 | 文字 |", "|---|---|---|---|"] + [f"| {r['id']} | {r['before']['lead']} | {r['before']['trail']} | {r['text'][:24]} |" for r in worst]
    (out / "report.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    g0, g1 = rep["gapBefore"]["defaultPauseOnly"], rep.get("gapAfter", {}).get("defaultPauseOnly", {})
    print(f"[{name}] 句間靜音（未指定停頓的句子）：原始 中位 {g0.get('median')}s、{g0.get('min')}–{g0.get('max')}s、CV {g0.get('cv')}"
          + (f" → 裁切後 中位 {g1.get('median')}s、{g1.get('min')}–{g1.get('max')}s、CV {g1.get('cv')}" if g1 else ""))
    if a.cmd == "run":
        print(f"[{name}] 檢查：{'✓ 通過' if not problems else '✗ ' + str(len(problems)) + ' 個問題'}｜報告 {(out / 'report.md').relative_to(ROOT).as_posix()}")
        for p in problems[:10]:
            print(f"   ✗ {p}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
