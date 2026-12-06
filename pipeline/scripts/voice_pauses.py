"""句內停頓與標點的對應（v0.4）：每一段靜音落在哪個標點上、實際有多長、該不該縮短。

配音的逐字時間（Whisper 對齊，<句>.json 的 boundaries）只包含「聽寫對得上的字」，所以不能用「第幾個字」去數——
這裡先把每個對上的字放回原文的位置，再看一段靜音前後兩個字之間的原文是什麼：
  * 兩個字之間只有標點 → 這段靜音屬於那個標點（clean）；
  * 中間還夾著沒對上的字 → 位置不確定（uncertain），量測會列出來，但不會動它；
  * 中間沒有標點 → 詞語中間的停頓（plain），不動。

動態停頓規則（只縮短、不加長；沒有停頓的標點不會被補上停頓）：
  逗號  ，,      超過 180 ms 才處理，縮到 120–180 ms（原本停得越久，留得越接近 180）
  頓號  、       超過 100 ms 才處理，縮到 60–100 ms
  其他（。！？；：…—）與詞語中間的停頓：不處理
而且只拿掉「真正安靜」的音框（低於響亮音量 50 dB）：停頓裡的換氣、尾音、子音起音都高於這個音量，會原樣留下；
安靜的部分不夠長時，能縮多少就縮多少，不會硬切。

    <CosyVoice venv python> scripts/voice_pauses.py measure --seq test040 [--src src] [--voice-dir …] [--name …] [--copies]
"""
from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from voice_flow_check import HOP, SR, frames_db, load, runs, speech_edges, speech_mask  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
PUNCT_CH = re.compile(r"[，。、！？；：,.!?;:…—–\-「」『』（）()\"“”'’·\s]")
COMMA, ENUM = "，,", "、"
# (超過這個長度才處理, 目標下限, 目標上限) 秒
RULES = {"comma": (0.18, 0.12, 0.18), "enum": (0.10, 0.06, 0.10)}
QUIET_REL = 50.0  # 低於「響亮音量 − 50 dB」才算可以拿掉的安靜音框
MIN_PAUSE = 0.06


def map_bounds(text: str, bounds: list[dict]) -> list[tuple[int, dict]]:
    """把對上的字放回原文：回傳 [(原文索引, boundary)]，對不上的 boundary 略過。"""
    out, i = [], 0
    low = text.lower()
    for b in bounds:
        w = PUNCT_CH.sub("", str(b.get("text", "")).lower())
        if not w:
            continue
        j = low.find(w, i)
        if j < 0:
            continue
        out.append((j, b))
        i = j + len(w)
    return out


def classify(text: str, mapped: list[tuple[int, dict]], t0: float, t1: float, others: list[tuple[float, float]] | None = None) -> dict:
    """一段靜音 [t0, t1] 屬於哪個標點。kind: comma｜enum｜other｜plain｜uncertain｜edge
    others：同一句裡所有的靜音 [(t0, t1)]，用來在「旁邊的字沒對上」時推斷（見下）。"""
    prev = [m for m in mapped if m[1]["end"] <= t0 + 0.09]
    nxt = [m for m in mapped if m[1]["start"] >= t1 - 0.09]
    if not prev or not nxt:
        return {"kind": "edge", "punct": ""}
    (i0, b0), (i1, b1) = prev[-1], nxt[0]
    w0 = PUNCT_CH.sub("", str(b0["text"]))
    between = text[i0 + len(w0):i1]
    speech_left = PUNCT_CH.sub("", between)
    marks = "".join(ch for ch in between if ch.strip() and PUNCT_CH.match(ch) and ch not in "「」『』（）()\"“”'’")
    ctx = {"before": w0, "after": PUNCT_CH.sub("", str(b1["text"])), "punct": marks}
    if speech_left:
        # 旁邊有字沒對上：只有在位置說得通時才推斷這段靜音屬於那個標點——
        #   兩個對上的字之間只有一組標點，而且
        #   (a) 標點緊接在前一個對上的字後面，這段靜音也緊接在那個字後面（0.15 秒內）、是這個區間的第一段；或
        #   (b) 標點緊接在後一個對上的字前面，這段靜音也剛好在那個字前面、是最後一段；或
        #   (c) 這個區間裡只有這一段夠長（≥ 0.12 秒）的靜音。
        groups = re.findall(r"[，,、。！？；：.!?;:…—]+", between)
        inside = sorted(o for o in (others or []) if o[0] >= b0["end"] - 0.09 and o[1] <= b1["start"] + 0.09)
        kind = None
        if len(groups) == 1 and inside:
            g = groups[0]
            head = PUNCT_CH.sub("", between[:between.index(g)])
            tail = PUNCT_CH.sub("", between[between.index(g) + len(g):])
            me = (t0, t1)
            near = lambda x, y: abs(x - y) < 1e-6  # noqa: E731
            is_first = near(inside[0][0], me[0])
            is_last = near(inside[-1][0], me[0])
            long_ones = [o for o in inside if o[1] - o[0] >= 0.12]
            if (not head and is_first and t0 - b0["end"] <= 0.15) or (not tail and is_last and b1["start"] - t1 <= 0.15) or (len(long_ones) == 1 and near(long_ones[0][0], me[0])):
                kind = "comma" if all(ch in COMMA for ch in g) else "enum" if all(ch in ENUM for ch in g) else "other"
        if kind:
            return {"kind": kind, **ctx, "inferred": True, "unmatched": speech_left[:6]}
        return {"kind": "uncertain", **ctx, "unmatched": speech_left[:6]}
    if not marks:
        return {"kind": "plain", **ctx}
    if all(ch in COMMA for ch in marks):
        return {"kind": "comma", **ctx}
    if all(ch in ENUM for ch in marks):
        return {"kind": "enum", **ctx}
    return {"kind": "other", **ctx}


def target_for(kind: str, dur: float) -> float | None:
    """這段停頓應該縮到多長；None = 不處理。"""
    if kind not in RULES:
        return None
    over, lo, hi = RULES[kind]
    if dur <= over:
        return None
    # 原本停得越久（說話的人在這裡換氣、轉折），保留得越接近上限；剛好超過門檻的縮到下限附近
    return round(lo + (hi - lo) * min(1.0, (dur - over) / 0.5), 3)


def pauses(x: np.ndarray, sr: int, text: str, bounds: list[dict]) -> tuple[list[dict], dict]:
    """句子內部的每一段靜音：位置、長度、對應的標點、其中「真正安靜」的最長一段。"""
    db = frames_db(x, sr)
    edge = speech_edges(db)
    if edge is None:
        return [], {}
    first, last, thr = edge
    mask, _ = speech_mask(db)
    quiet = db < (thr["loudDb"] - QUIET_REL)
    mapped = map_bounds(text, bounds)
    out = []
    all_runs = [(first + a, first + b) for a, b in runs(mask[first:last], False) if (b - a) * HOP >= MIN_PAUSE]
    times = [(a * HOP, b * HOP) for a, b in all_runs]
    for a, b in all_runs:
        dur = (b - a) * HOP
        q = [(qa, qb) for qa, qb in runs(quiet[a:b], True)]
        qa, qb = max(q, key=lambda r: r[1] - r[0]) if q else (0, 0)
        c = classify(text, mapped, a * HOP, b * HOP, times)
        out.append({"t0": round(a * HOP, 3), "t1": round(b * HOP, 3), "dur": round(dur, 3), **c,
                    "quiet": [a + qa, a + qb], "quietDur": round((qb - qa) * HOP, 3), "target": target_for(c["kind"], dur)})
    return out, thr


def lines_of(src: str, seq: str) -> list[dict]:
    nar = json.loads((ROOT / src / "data" / "narration.json").read_text(encoding="utf-8"))
    return [{**ln, "scene": sc["id"]} for sc in nar["sequences"][seq]["scenes"] for ln in sc["lines"]]


def st(v: list[float]) -> str:
    if not v:
        return "—"
    s = sorted(v)
    q = lambda p: s[min(len(s) - 1, int(round(p * (len(s) - 1))))]  # noqa: E731
    return f"{len(s)} 處｜最小 {s[0]:.2f}｜中位 {q(0.5):.2f}｜平均 {statistics.fmean(s):.2f}｜P90 {q(0.9):.2f}｜最大 {s[-1]:.2f}"


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["measure"])
    ap.add_argument("--seq", required=True)
    ap.add_argument("--src", default="src")
    ap.add_argument("--voice-dir", default=None)
    ap.add_argument("--name", default=None)
    ap.add_argument("--copies", action="store_true", help="量測 _flow 複本（處理後），預設量測原始 .mp3")
    a = ap.parse_args()
    cn = a.src.rstrip("/").endswith("src_cn")
    vdir = ROOT / (a.voice_dir or ("public/assets/audio/voiceover_cosy_cn" if cn else "public/assets/audio/voiceover_cosy")) / a.seq
    name = a.name or a.seq
    rows, by = [], {}
    for ln in lines_of(a.src, a.seq):
        mp3 = vdir / f"{ln['id']}.mp3"
        mj = mp3.with_suffix(".json")
        if not (mp3.exists() and mj.exists()):
            continue
        meta = json.loads(mj.read_text(encoding="utf-8"))
        text = meta.get("ttsText") or meta.get("speak") or ln.get("speak") or ln["subtitle"]
        if a.copies:
            fl = meta.get("flow") or {}
            path, bounds = mp3.parent / "_flow" / f"{mp3.stem}.wav", fl.get("boundaries") or []
            if not path.exists():
                continue
        else:
            path, bounds = mp3, meta.get("boundaries") or []
        ps, _ = pauses(load(path), SR, text, bounds)
        for p in ps:
            by.setdefault(p["kind"], []).append(p["dur"])
            rows.append({"line": ln["id"], **{k: v for k, v in p.items() if k != "quiet"}})
    n_comma_text = sum((json.loads((vdir / f"{ln['id']}.json").read_text(encoding="utf-8")).get("ttsText") or ln["subtitle"]).count("，") for ln in lines_of(a.src, a.seq) if (vdir / f"{ln['id']}.json").exists())
    print(f"[{name}] 句內停頓（{'複本' if a.copies else '原始音檔'}，≥ {MIN_PAUSE * 1000:.0f} ms）；文字裡共有 {n_comma_text} 個逗號")
    for k, label in (("comma", "逗號"), ("enum", "頓號"), ("other", "其他標點"), ("plain", "詞語中間"), ("uncertain", "位置不確定")):
        print(f"   {label}：{st(by.get(k, []))}")
    c = by.get("comma", [])
    if c:
        print(f"   逗號停頓超過 180 ms 的：{sum(1 for d in c if d > 0.18)}／{len(c)}；落在 120–180 ms 的：{sum(1 for d in c if 0.12 <= d <= 0.18)}")
    out = ROOT / "out" / "voice_trim" / name
    out.mkdir(parents=True, exist_ok=True)
    (out / f"pauses.{'after' if a.copies else 'before'}.json").write_text(json.dumps({"name": name, "copies": a.copies, "byKind": {k: sorted(v) for k, v in by.items()}, "pauses": rows}, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
