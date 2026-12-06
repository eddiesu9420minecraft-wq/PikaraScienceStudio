"""
音訊品質檢查（v0.4.0）：python scripts/qa_audio.py --seq ep18 [--src src] [--mix-name X] [--video 成片.mp4]
  → out/qa/<mixname>.audio.json ＋ .audio.md；有任何 FAIL 時結束碼 1。

全部以實際音檔量測（母帶、四條音軌、每句旁白），不是看設定：
  1 loudness   成品響度 -16 ±1 LUFS、真峰值 ≤ -1.5 dBTP、削波（≥ 0.999 的樣本數與連續段）；--video 時也檢查影片的音軌
  2 bgm_level  說話時配樂是否太大聲（3 秒 short-term 響度，旁白須比配樂大 14 dB 以上）
  3 sfx_sync   每個音效在音效軌上的實際起音時間 vs 規劃時間（> 20 ms 警告、> 50 ms 失敗）
  4 music_cut  配樂是否被硬切（片尾與每個換曲點：60 ms 內掉 18 dB 以上）、接點爆音（樣本不連續）
  5 voice      旁白異常停頓（句中靜音 > 0.6 秒警告、> 1.0 秒失敗；標點處放寬）、句間停頓與腳本不符、語速離群
  6 subtitle   字幕與旁白是否同步（每段字幕 vs 該句音檔的實際起訖）
  7 license    用到的每個素材都有授權紀錄
  8 sfx_mask   說話時音效是否蓋過旁白
"""
from __future__ import annotations

import argparse
import array
import json
import math
import re
import statistics
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import audio_library as L  # noqa: E402
import audio_sfx  # noqa: E402

ROOT, PUBLIC, SR = L.ROOT, L.PUBLIC, L.SR
PUNCT = "，。？！；：、,.?!;:…—「」『』（）()"
sys.stdout.reconfigure(encoding="utf-8")


def check(cid: str, title: str, status: str, detail: str, items: list | None = None, **extra) -> dict:
    return {"id": cid, "title": title, "status": status, "detail": detail, "items": items or [], **extra}


def worst(*st: str) -> str:
    return "fail" if "fail" in st else ("warn" if "warn" in st else "pass")


def ts(t: float) -> str:
    return f"{int(t // 60)}:{t % 60:05.2f}"


def rms_db(seg) -> float:
    if not len(seg):
        return -120.0
    return 10 * math.log10(sum(map(int.__mul__, seg, seg)) / len(seg) / 32768.0 ** 2 + 1e-12)


def envelope(pcm: array.array, hop: int) -> list[float]:
    """每 hop 個樣本的 RMS（dBFS）。"""
    return [rms_db(pcm[i:i + hop]) for i in range(0, len(pcm) - hop + 1, hop)]


# ---------------- 1 loudness / clipping ----------------

def clipping(path: Path) -> dict:
    pcm = L.decode(path)
    hi, lo = max(pcm, default=0), min(pcm, default=0)
    thr = int(0.999 * 32767)
    if hi < thr and lo > -thr:
        return {"clipped": 0, "runs": 0, "peak": round(L.db(max(hi, -lo) / 32768), 2)}
    n = runs = cur = 0
    for v in pcm:
        if v >= thr or v <= -thr:
            n += 1
            cur += 1
        else:
            if cur >= 3:
                runs += 1
            cur = 0
    return {"clipped": n, "runs": runs + (1 if cur >= 3 else 0), "peak": round(L.db(max(hi, -lo) / 32768), 2)}


def check_loudness(path: Path, label: str, cid: str) -> dict:
    i, tp = L.ebur128(path)
    cl = clipping(path)
    st = "pass"
    notes = []
    if abs(i + 16) > 1.0:
        st = "fail"
        notes.append(f"響度 {i:.1f} LUFS 超出 -16 ±1")
    elif abs(i + 16) > 0.5:
        st = worst(st, "warn")
        notes.append(f"響度 {i:.1f} LUFS 超出 ±0.5")
    if tp > -1.0:
        st = "fail"
        notes.append(f"真峰值 {tp:.1f} dBTP 高於 -1.0")
    elif tp > -1.5 + 0.05:
        st = worst(st, "warn" if cid != "loudness" else "fail")
        notes.append(f"真峰值 {tp:.1f} dBTP 高於 -1.5")
    if cl["runs"] > 0 or cl["clipped"] > 8:
        st = "fail"
        notes.append(f"削波：{cl['clipped']} 個樣本 ≥ 0.999，其中連續 3 個以上 {cl['runs']} 段")
    elif cl["clipped"]:
        st = worst(st, "warn")
        notes.append(f"{cl['clipped']} 個樣本達到 0.999")
    return check(cid, f"響度／真峰值／削波（{label}）", st,
                 f"{i:.1f} LUFS，真峰值 {tp:.1f} dBTP，樣本峰值 {cl['peak']:.1f} dBFS，削波樣本 {cl['clipped']}" + ("；" + "；".join(notes) if notes else ""),
                 lufs=round(i, 2), truePeak=round(tp, 2), clippedSamples=cl["clipped"], clippedRuns=cl["runs"])


# ---------------- 2 / 8 level vs voice ----------------

def level_vs_voice(v_rows, o_rows, spans, gain_delta: float, col: int, need: float, fail_below: float, cid: str, title: str, what: str, floor: float, vfloor: float = -40.0) -> dict:
    om = {round(t, 1): r for t, *r in o_rows}
    bad, n, deltas = [], 0, []
    for t, *r in v_rows:
        k = round(t, 1)
        w = 3.0 if col == 1 else 0.4
        if k not in om or r[col] < vfloor or om[k][col] < floor:
            continue
        if audio_sfx.overlap(spans, t - w, t) < 0.97 * w:
            continue
        d = r[col] - om[k][col] + gain_delta
        n += 1
        deltas.append(d)
        if d < need:
            bad.append((d, t))
    if not n:
        return check(cid, title, "pass", f"說話區段內沒有可比較的{what}（{what}軌是靜音或沒有旁白）")
    bad.sort()
    groups: list[tuple[float, float]] = []
    for d, t in sorted(bad, key=lambda x: x[1]):
        if groups and t - groups[-1][1] < 1.0:
            groups[-1] = (min(groups[-1][0], d), t) if False else (groups[-1][0], t)
        else:
            groups.append((t, t))
    mn, med = min(deltas), statistics.median(deltas)
    frac = len(bad) / n
    st = "pass"
    if mn < fail_below or frac > 0.05:
        st = "fail"
    elif bad:
        st = "warn"
    items = [{"time": round(t, 1), "at": ts(t), "deltaDb": round(d, 1)} for d, t in bad[:12]]
    return check(cid, title, st, f"說話時旁白比{what}大：中位數 {med:.1f} dB、最小 {mn:.1f} dB（需 ≥ {need:.0f} dB）；{len(bad)}/{n} 個視窗不足（{frac:.1%}）", items,
                 medianDb=round(med, 2), minDb=round(mn, 2), windows=n, badWindows=len(bad))


def _merge(spans, gap):
    out = []
    for s, e in sorted(spans):
        if out and s - out[-1][1] < gap:
            out[-1][1] = max(out[-1][1], e)
        else:
            out.append([s, e])
    return out


# ---------------- 3 sfx sync ----------------

def check_sfx_sync(stem: Path, cues: list[dict]) -> dict:
    items, errs, skipped = [], [], 0
    todo = [c for c in cues if c.get("syncCheck") and c.get("kind") != "ambience"]
    times = sorted(c["time"] for c in cues if c.get("kind") != "ambience")
    for c in todo:
        t = c["time"]
        pre, post = 0.20, 0.20
        a = int(round((t - pre) * SR))
        pcm, ch, _ = L.read_wav(stem, max(0, a), int((pre + post) * SR))
        mono = pcm[0::2] if ch == 2 else pcm
        hop = 24  # 0.5 ms
        env = [math.sqrt(sum(map(int.__mul__, mono[i:i + hop], mono[i:i + hop])) / hop) for i in range(0, len(mono) - hop, hop)]
        if not env:
            continue
        off = (max(0, a) / SR)
        k_t = int((t - off) * SR / hop)
        lo, hi = max(0, k_t - int(0.1 * SR / hop)), min(len(env), k_t + int(0.1 * SR / hop))
        peak = max(env[lo:hi], default=0.0)
        before = max(env[max(0, lo - int(0.08 * SR / hop)):max(1, lo)], default=0.0)
        if peak < 12 or before > 0.5 * peak:
            skipped += 1  # buried under the tail of another sound: the onset cannot be isolated
            continue
        thr = max(0.3 * peak, before * 1.5)
        k = next((j for j in range(lo, hi) if env[j] >= thr), None)
        if k is None:
            skipped += 1
            continue
        err = (off + k * hop / SR) - t
        errs.append(abs(err) * 1000)
        if abs(err) * 1000 > 20:
            items.append({"id": c["id"], "time": round(t, 3), "at": ts(t), "errorMs": round(err * 1000, 1), "scene": c.get("scene"), "anchor": c.get("anchor")})
    if not todo:
        return check("sfx_sync", "音效同步", "pass", "沒有需要檢查起音的音效")
    if not errs:
        return check("sfx_sync", "音效同步", "warn", f"{len(todo)} 個音效都無法在音效軌上辨識出起音（{skipped} 個被其他聲音蓋住或音量過低）")
    mx = max(errs)
    st = "fail" if mx > 50 else ("warn" if mx > 20 else "pass")
    items.sort(key=lambda x: -abs(x["errorMs"]))
    return check("sfx_sync", "音效同步", st, f"量測 {len(errs)} 個音效的實際起音：最大誤差 {mx:.1f} ms、平均 {sum(errs) / len(errs):.1f} ms（60fps 一格＝16.7 ms）"
                 + (f"；{skipped} 個被其他聲音蓋住，無法單獨量測" if skipped else ""), items[:20], maxErrorMs=round(mx, 1), measured=len(errs), skipped=skipped)


# ---------------- 4 music truncation / clicks ----------------

def check_music(stem: Path, score: dict | None, total: float) -> dict:
    rate = 8000
    pcm = L.decode(stem, sr=rate, ch=1)
    hop = 80  # 10 ms
    env = envelope(pcm, hop)
    n = len(env)
    trans = [t["time"] for t in (score or {}).get("transitions", [])]
    silent = [(c["start"], c["end"]) for c in (score or {}).get("cues", []) if not c.get("track")]
    cliffs = []
    splice = set(trans)
    for c in (score or {}).get("cues", []):
        splice.update(x for sg in c.get("segments", []) for x in (sg["start"], sg["end"]))
    i = 50
    while i < n - 26:
        before = sum(env[i - 50:i]) / 50
        if before > -52:
            lvl6 = max(env[i + 6:i + 26])  # 60 ms later, and it stays down for 200 ms
            if before - lvl6 > 18 and before - env[i] < 6:
                t = i / 100
                # a real hard cut: at an engine splice, or the music vanishes (digital silence for a second) in the middle of a cue
                gone = i + 110 < n and max(env[i + 10:i + 110]) < -72 and not any(a_ - 0.5 <= t <= b_ for a_, b_ in silent)
                where = "片尾" if t > total - 0.3 else ("接點" if any(abs(t - x) < 0.25 for x in splice) else ("音樂中斷" if gone else "樂句休止"))
                cliffs.append({"time": round(t, 2), "at": ts(t), "dropDb": round(before - lvl6, 1), "levelBeforeDb": round(before, 1), "where": where})
                i += 50
                continue
        i += 1
    # ending: the last 60 ms must be (near) silent, reached by a decay — not by the file simply stopping
    tail = max(env[-6:]) if n >= 6 else -120.0
    before_tail = max(env[-60:-40]) if n >= 60 else tail
    hard_end = tail > -45 or (tail > -60 and tail > before_tail - 6)   # audible at the last frame, or not even decaying
    # clicks at splice points: sample jump far beyond the local slope
    clicks = []
    pts = set(trans)
    for c in (score or {}).get("cues", []):
        for s in c.get("segments", []):
            pts.add(s["start"])
            pts.add(s["end"])
        if c.get("endTail"):
            pts.add(c["endTail"]["at"])
    for t in sorted(pts):
        a = int(round((t - 0.1) * SR))
        seg, ch, _ = L.read_wav(stem, max(0, a), int(0.2 * SR))
        mono = seg[0::2] if ch == 2 else seg
        if len(mono) < 2000:
            continue
        d = [abs(mono[k + 1] - mono[k]) for k in range(len(mono) - 1)]
        mid = len(d) // 2
        k = max(range(mid - 96, mid + 96), key=lambda q: d[q])
        near = d[k]
        ref = sorted(d[:mid - 480] + d[mid + 480:])
        typical = ref[int(len(ref) * 0.999)] if ref else 0
        # a click is ONE isolated step; a note attack on the downbeat is followed by more large steps and is not a click
        around = sorted(d[k - 8:k] + d[k + 1:k + 9])
        isolated = near > 5 * max(around[-2] if len(around) >= 2 else 0, 1)
        if near > 2500 and near > 5 * max(typical, 1) and isolated:
            clicks.append({"time": round(t, 3), "at": ts(t), "jump": near, "typical": typical})
    st = "pass"
    notes = []
    crit = [c for c in cliffs if c["where"] != "樂句休止"]
    if crit or hard_end:
        st = "fail"
    if clicks:
        st = worst(st, "fail")
    if hard_end:
        notes.append(f"片尾最後 60 ms 仍有 {tail:.1f} dBFS（音樂被硬切）")
    if crit:
        notes.append(f"{len(crit)} 處硬切（60 ms 內掉 18 dB 以上）")
    if cliffs and not crit:
        notes.append(f"沒有硬切；曲中有 {len(cliffs)} 處樂句本身的休止（不算問題）")
    if clicks:
        notes.append(f"{len(clicks)} 個接點有爆音")
    return check("music_cut", "配樂收尾與接點", st, f"檢查片尾與 {len(trans)} 個換曲點、{len(pts)} 個接點：" + ("；".join(notes) if notes else "沒有硬切，沒有爆音；片尾自然收掉")
                 + f"（片尾最後 60 ms {tail:.1f} dBFS）", (crit + [c for c in cliffs if c not in crit])[:15] + clicks[:10], cliffs=len(cliffs), clicks=len(clicks), tailDb=round(tail, 1))


# ---------------- 5 / 6 voice + subtitles ----------------

def line_silences(pcm: array.array, rate: int) -> tuple[float, float, list[tuple[float, float]]]:
    """回傳 (開頭靜音秒數, 結尾靜音秒數, 句中靜音 [(起, 長)])。門檻＝該句峰值 RMS 以下 38 dB（至少 -55 dBFS）。"""
    hop = rate // 100
    env = envelope(pcm, hop)
    if not env:
        return 0.0, 0.0, []
    thr = max(max(env) - 38, -55)
    voiced = [e > thr for e in env]
    if True not in voiced:
        return len(env) / 100, 0.0, []
    first = voiced.index(True)
    last = len(voiced) - 1 - voiced[::-1].index(True)
    sil, run = [], 0
    for k in range(first, last + 1):
        if not voiced[k]:
            run += 1
        else:
            if run >= 30:
                sil.append(((k - run) / 100, run / 100))
            run = 0
    return first / 100, (len(voiced) - 1 - last) / 100, sil


def at_punctuation(meta: dict, tempo: float, t: float, speak: str) -> bool:
    words = [b for b in meta.get("boundaries") or [] if b.get("type") == "WordBoundary"]
    if not words:
        return any(p in speak for p in PUNCT)  # no word timing: cannot tell → assume it may be punctuation
    pos = 0
    for w in words:
        txt = w.get("text", "")
        k = speak.find(txt, pos) if txt else -1
        if k >= 0:
            pos = k + len(txt)
        if w["end"] / tempo >= t - 0.12:
            nxt = speak[pos:pos + 2]
            return any(ch in PUNCT or ch.isspace() for ch in nxt) or pos >= len(speak)
    return True


def _load_punct_pause():
    """build_timeline.py 的 punct_pause（同一套規則，不另外抄一份）。"""
    try:
        src = (ROOT / "scripts" / "build_timeline.py").read_text(encoding="utf-8")
        ns: dict = {"re": re}
        exec(src[src.index("GAP_TARGET ="):src.index("def build(")], ns)  # noqa: S102
        return ns["punct_pause"]
    except (OSError, ValueError, KeyError):
        return None


PUNCT_PAUSE = _load_punct_pause()


def check_voice(tl: dict, nar: dict | None, defaults: dict) -> tuple[dict, dict]:
    lines = [l for l in tl["lines"] if not l.get("estimated") and (PUBLIC / l["audio"]).is_file()]
    rate = 16000
    with ThreadPoolExecutor(max_workers=8) as ex:
        pcms = list(ex.map(lambda l: L.decode(PUBLIC / l["audio"], sr=rate, ch=1), lines))
    nl = {l["id"]: (l, s) for s in (nar or {}).get("scenes", []) for l in s.get("lines", [])}
    last_of_scene = {s["lines"][-1]["id"] for s in (nar or {}).get("scenes", []) if s.get("lines")}
    items, st = [], "pass"
    lead: dict[str, tuple[float, float]] = {}
    cps = []
    for l, p in zip(lines, pcms):
        a, b, sil = line_silences(p, rate)
        lead[l["id"]] = (a, b)
        meta = {}
        try:
            meta = json.loads((PUBLIC / Path(l.get("sourceAudio") or l["audio"]).with_suffix(".json")).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            pass
        # 動態停頓規則（v0.4，voice_pauses.py）：逗號 ≤ 0.18 s、頓號 ≤ 0.10 s 是目標；配音步驟只會把超過的停頓縮到這個範圍，
        # 所以超過很多（逗號 > 0.40 s、頓號 > 0.30 s）表示沒有處理到。其他標點後的停頓與詞語中間的停頓照舊。
        fl = meta.get("flow") or {}
        comma_at = {round(e["at"] / float(l.get("tempo") or 1.0), 2): e for e in fl.get("edits") or [] if str(e.get("kind", "")).rstrip("~") in ("comma", "enum")}
        for t0, d in sil:
            punct = at_punctuation(meta, float(l.get("tempo") or 1.0), t0, l.get("speak") or l.get("subtitle", ""))
            warn_at, fail_at = (1.0, 1.5) if punct else (0.6, 1.0)
            if d > warn_at:
                s = "fail" if d > fail_at else "warn"
                st = worst(st, s)
                items.append({"type": "句中停頓", "line": l["id"], "at": ts(l["start"] + t0), "time": round(l["start"] + t0, 2), "seconds": round(d, 2),
                              "atPunctuation": punct, "status": s, "text": l.get("subtitle", "")[:30]})
        units = len(re.findall(r"[一-鿿]", l.get("speak") or l.get("subtitle", ""))) + len(re.findall(r"[A-Za-z]+|\d+", l.get("speak") or l.get("subtitle", "")))
        voiced = l["duration"] - a - b
        if units >= 5 and voiced > 0.5:
            cps.append((units / voiced, l))
    # inter-line gaps vs the scripted pause
    gaps_bad = 0
    al = tl["lines"]
    for x, y in zip(al, al[1:]):
        if x.get("estimated") or y.get("estimated"):
            continue
        nx = nl.get(x["id"], ({}, {}))[0]
        # 句間停頓的預期值：腳本寫的 pauseAfter → 幕尾的 sceneGap → 播的是裁切複本時依結尾標點（build_timeline.punct_pause，
        # 再加回音檔自己的緩衝，與「聽到的」間隔比較）→ 舊的固定 pauseAfter
        if "pauseAfter" in nx:
            scripted = nx["pauseAfter"]
        elif x["id"] in last_of_scene:
            scripted = defaults.get("sceneGap", 0.8)
        elif "/_flow/" in x["audio"] and PUNCT_PAUSE:
            scripted = PUNCT_PAUSE(nx.get("subtitle", ""), nx.get("speaker") != nl.get(y["id"], ({}, {}))[0].get("speaker"))
        else:
            scripted = defaults.get("pauseAfter", 0.38)
        gap = y["start"] - x["end"]
        dev = gap - scripted
        if gap < -0.05 or dev > 0.35 or dev < -0.12:
            s = "fail" if (gap < -0.3 or dev > 1.5) else "warn"
            st = worst(st, s)
            gaps_bad += 1
            items.append({"type": "句間停頓", "line": x["id"], "at": ts(x["end"]), "time": round(x["end"], 2), "seconds": round(gap, 2), "scripted": scripted,
                          "status": s, "text": "與下一句重疊" if gap < -0.05 else f"腳本 {scripted}s"})
    outl = 0
    if len(cps) >= 8:
        vals = [c for c, _ in cps]
        med = statistics.median(vals)
        mad = statistics.median(abs(v - med) for v in vals) or 0.3
        for c, l in cps:
            z = 0.6745 * (c - med) / mad
            if abs(z) > 4.0:
                outl += 1
                st = worst(st, "warn")
                items.append({"type": "語速離群", "line": l["id"], "at": ts(l["start"]), "time": round(l["start"], 2), "cps": round(c, 2), "z": round(z, 1), "status": "warn",
                              "text": l.get("subtitle", "")[:30]})
        rate_note = f"語速中位數 {med:.2f} 字/秒，離群 {outl} 句"
    else:
        rate_note = "句數太少，不檢查語速離群"
    n_sil = sum(1 for i in items if i["type"] == "句中停頓")
    voice = check("voice", "旁白停頓與語速", st, f"{len(lines)} 句：句中異常停頓 {n_sil} 處、句間停頓與腳本不符 {gaps_bad} 處；{rate_note}", sorted(items, key=lambda i: (i["status"] != "fail", i["time"]))[:40])
    # ---- subtitles
    sitems, sst = [], "pass"
    li = 0
    by_line: dict[str, list[dict]] = {}
    for c in tl.get("cues", []):
        while li + 1 < len(al) and c["start"] >= al[li + 1]["start"] - 1e-6:
            li += 1
        by_line.setdefault(al[li]["id"], []).append(c)
    drift = []
    for l in al:
        cs = by_line.get(l["id"])
        if l.get("estimated"):
            continue
        if not cs:
            sst = worst(sst, "fail")
            sitems.append({"line": l["id"], "at": ts(l["start"]), "problem": "這一句沒有字幕", "status": "fail"})
            continue
        a, b = lead.get(l["id"], (0.0, 0.0))
        v0, v1 = l["start"] + a, l["end"] - b
        d0, d1 = cs[0]["start"] - v0, cs[-1]["end"] - v1
        drift.append(abs(d0))
        s = "pass"
        if d0 > 0.35 or d0 < -0.8 or d1 < -0.7 or d1 > 2.0:
            s = "fail" if (d0 > 0.8 or d0 < -1.5 or d1 < -1.0) else "warn"
        if any(y["start"] < x["end"] - 0.02 for x, y in zip(cs, cs[1:])):
            s = worst(s, "warn")
        if s != "pass":
            sst = worst(sst, s)
            sitems.append({"line": l["id"], "at": ts(l["start"]), "startDrift": round(d0, 2), "endDrift": round(d1, 2), "status": s,
                           "problem": "字幕比聲音晚出現" if d0 > 0.35 else ("字幕比聲音早太多" if d0 < -0.8 else ("字幕在話說完前消失（音檔比逐字對齊長，可能有多餘的語音）" if d1 < -0.7 else "字幕停留過久／重疊"))})
    sub = check("subtitle", "字幕與旁白同步", sst, f"{len(tl.get('cues', []))} 段字幕對 {len(al)} 句：字幕起點與實際出聲的差距中位數 "
                + (f"{statistics.median(drift) * 1000:.0f} ms、最大 {max(drift) * 1000:.0f} ms" if drift else "—") + f"；有問題 {len(sitems)} 句", sitems[:30])
    return voice, sub


# ---------------- 7 license ----------------

def check_license(score: dict | None, cues: list[dict], lib: dict) -> dict:
    used = sorted({c["track"] for c in (score or {}).get("cues", []) if c.get("track")} | {c["id"] for c in cues})
    items = []
    st = "pass"
    for u in used:
        it = lib.get(u)
        if u.startswith("user:"):
            st = worst(st, "warn")
            items.append({"id": u, "problem": "以 --bgm 直接指定的音樂沒有授權紀錄；請確認你有權使用，或改用 audio_library.py import 匯入並填寫授權", "status": "warn"})
        elif it is None:
            st = "fail"
            items.append({"id": u, "problem": "素材庫裡找不到這個素材（無法確認授權）", "status": "fail"})
        elif not L.has_license(it):
            st = "fail"
            items.append({"id": u, "problem": "缺少授權紀錄", "status": "fail"})
    n_user = sum(1 for u in used if lib.get(u, {}).get("_user"))
    return check("license", "素材授權", st, f"用到 {len(used)} 個素材（使用者匯入 {n_user} 個）：" + ("全部都有授權紀錄" if st == "pass" else f"{len(items)} 個有問題"), items, used=used)


# ---------------- main ----------------

def run(a) -> tuple[dict, int]:
    name = a.mix_name or a.seq
    src = ROOT / a.src
    tlp = src / "data" / "timeline.generated.json"
    try:
        tl = json.loads(tlp.read_text(encoding="utf-8"))[a.seq]
    except (OSError, KeyError):
        raise L.AudioError(f"找不到 {a.seq} 的時間軸（{tlp}）")
    try:
        nd = json.loads((src / "data" / "narration.json").read_text(encoding="utf-8"))
        nar, defaults = nd["sequences"].get(a.seq), {**nd.get("defaults", {}), **{k: v for k, v in (nd["sequences"].get(a.seq) or {}).items() if k in nd.get("defaults", {})}}
    except (OSError, KeyError, json.JSONDecodeError):
        nar, defaults = None, {}
    total = tl["totalFrames"] / tl["fps"]
    mixdir = PUBLIC / "assets" / "audio" / "mix"
    final = mixdir / f"{name}.wav"
    stems = {k: mixdir / f"_{name}" / "stems" / f"{k}.wav" for k in ("voice", "bgm", "sfx", "ambience")}
    if not final.is_file():
        raise L.AudioError(f"找不到混音成品 {final}，請先執行 mix_audio.py --seq {a.seq}")

    def load(p: Path):
        return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else None
    score, cue_rep, mix = (load(ROOT / "out" / "audio" / f"{name}.{k}.json") for k in ("score", "cues", "mix"))
    cues = (cue_rep or {}).get("cues", []) if isinstance(cue_rep, dict) else (cue_rep or [])
    gains = (mix or {}).get("gains") or {}
    lib = L.load_library()
    checks = [check_loudness(final, "母帶", "loudness")]
    dur = L.wav_frames(final) / SR
    if abs(dur - total) > 0.05:
        checks[0]["status"] = "fail"
        checks[0]["detail"] += f"；長度 {dur:.2f}s 與時間軸 {total:.2f}s 不符"
    if a.video:
        vp = Path(a.video)
        if not vp.is_file():
            raise L.AudioError(f"找不到影片：{a.video}")
        tmp = ROOT / "out" / "qa" / f"_{name}.video_audio.wav"
        tmp.parent.mkdir(parents=True, exist_ok=True)
        L.ff(["-i", str(vp), "-vn", "-ar", str(SR), "-ac", "2", "-c:a", "pcm_s16le", str(tmp)])
        c = check_loudness(tmp, f"影片音軌 {vp.name}", "loudness_video")
        vd = L.wav_frames(tmp) / SR
        if abs(vd - total) > 0.25:
            c["status"] = worst(c["status"], "warn")
            c["detail"] += f"；影片音軌長度 {vd:.2f}s 與時間軸 {total:.2f}s 相差 {vd - total:+.2f}s"
        checks.append(c)
        tmp.unlink(missing_ok=True)
    have = all(p.is_file() for p in stems.values())
    if have:
        spans = audio_sfx.speech_spans(tl)
        with ThreadPoolExecutor(max_workers=3) as ex:
            ser = dict(zip(("voice", "bgm", "sfx"), ex.map(lambda k: L.ebur128(stems[k], series=True)[2], ("voice", "bgm", "sfx"))))
        g = lambda k: float(gains.get(k, 0.0))  # noqa: E731
        spans = [(x, y) for x, y in _merge(spans, 0.45)]
        checks.append(level_vs_voice(ser["voice"], ser["bgm"], spans, g("voice") - g("bgm"), 1, 14.0, 10.0, "bgm_level", "配樂是否太大聲", "配樂", -70))
        checks.append(check_sfx_sync(stems["sfx"], cues))
        checks.append(check_music(stems["bgm"], score, total))
    else:
        miss = "、".join(k for k, p in stems.items() if not p.is_file())
        for cid, title in (("bgm_level", "配樂是否太大聲"), ("sfx_sync", "音效同步"), ("music_cut", "配樂收尾與接點")):
            checks.append(check(cid, title, "warn", f"缺少音軌（{miss}），無法檢查；這個混音可能是 v0.3 流程產生的"))
    v, s = check_voice(tl, nar, defaults)
    checks += [v, s, check_license(score, cues, lib)]
    if have:
        checks.append(level_vs_voice(ser["voice"], ser["sfx"], spans, g("voice") - g("sfx"), 0, 6.0, 0.0, "sfx_mask", "音效是否蓋過旁白", "音效", -50, vfloor=-28.0))
    order = ["loudness", "loudness_video", "bgm_level", "sfx_sync", "music_cut", "voice", "subtitle", "license", "sfx_mask"]
    checks.sort(key=lambda c: order.index(c["id"]))
    n = {s_: sum(1 for c in checks if c["status"] == s_) for s_ in ("pass", "warn", "fail")}
    rep = {"version": 1, "seq": a.seq, "mixName": name, "ok": n["fail"] == 0, "summary": n, "duration": round(total, 3), "master": final.relative_to(ROOT).as_posix(),
           "video": str(a.video) if a.video else None, "checkedAt": time.strftime("%Y-%m-%dT%H:%M:%S"), "checks": checks}
    return rep, (1 if n["fail"] else 0)


def to_md(rep: dict) -> str:
    zh = {"pass": "通過", "warn": "警告", "fail": "失敗"}
    L_ = [f"# 音訊品質檢查：{rep['mixName']}", "", f"- 結果：**{'通過' if rep['ok'] else '未通過'}**（通過 {rep['summary']['pass']}、警告 {rep['summary']['warn']}、失敗 {rep['summary']['fail']}）",
          f"- 成品：`{rep['master']}`　長度 {rep['duration']:.1f}s　檢查時間 {rep['checkedAt']}", "", "| 項目 | 結果 | 說明 |", "|---|---|---|"]
    for c in rep["checks"]:
        L_.append(f"| {c['title']} | {zh[c['status']]} | {c['detail']} |")
    for c in rep["checks"]:
        if c["items"]:
            L_ += ["", f"## {c['title']}（{zh[c['status']]}）", ""]
            for it in c["items"][:25]:
                L_.append("- " + "，".join(f"{k}={v}" for k, v in it.items() if v is not None))
    return "\n".join(L_) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description="音訊品質檢查")
    ap.add_argument("--seq", required=True)
    ap.add_argument("--src", default="src")
    ap.add_argument("--mix-name", default=None)
    ap.add_argument("--video", default=None)
    a = ap.parse_args()
    try:
        rep, code = run(a)
    except L.AudioError as e:
        print(f"[錯誤] {e}")
        return 1
    out = ROOT / "out" / "qa"
    out.mkdir(parents=True, exist_ok=True)
    name = a.mix_name or a.seq
    (out / f"{name}.audio.json").write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
    (out / f"{name}.audio.md").write_text(to_md(rep), encoding="utf-8")
    mark = {"pass": "PASS", "warn": "WARN", "fail": "FAIL"}
    for c in rep["checks"]:
        print(f"  [{mark[c['status']]}] {c['title']}：{c['detail']}")
    print(f"[{name}] 音訊 QA {'通過' if rep['ok'] else '未通過'}（通過 {rep['summary']['pass']}、警告 {rep['summary']['warn']}、失敗 {rep['summary']['fail']}）→ out/qa/{name}.audio.md")
    return code


if __name__ == "__main__":
    sys.exit(main())
