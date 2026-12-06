"""
音效／環境音引擎（v0.4.0）。由 mix_audio.py 呼叫；也可單獨執行：
  python scripts/audio_sfx.py --seq ep17 [--src src] [--mix-name X] [--plan 檔]

音效來源（依序）：
  1. 音訊規劃 <src>/data/audio/<seq>.json 的 sfx／ambience（導演規劃與動畫作者寫的，引用與動畫相同的旁白錨點 → 聲畫同步）
  2. 沒有規劃時的保守自動規則：換幕轉場音、少量錨點提示音、角色開口前的小聲音、片尾鐘聲（有最小間隔與密度上限，素材輪替不重複）
  3. 配樂引擎回報的重點（hits）會加上一個重音（impact／riser／drop）
對齊：每個音效以清單的 onsetMs（聽覺上的「打點」）對準 cue 時間，而不是檔案開頭；riser 類的結尾對準 cue。
不蓋過旁白：與說話重疊的音效依類別再降幾 dB（ui／char 輕、hit／transition 降更多），"snap": true 的可在 120 ms 內挪到停頓處；
每 10 秒的音效數有上限；環境音在說話時由混音階段壓得更深。
增益定義：sfx 的 gain＝加在素材上的 dB（素材已正規化到最響 100 ms 的 RMS＝-12 dBFS）；ambience 的 gain＝環境音底噪的目標響度（LUFS，ducking 之前）。
輸出：SFX 軌、Ambience 軌，以及 out/audio/<mixname>.cues.json。
"""
from __future__ import annotations

import argparse
import array
import bisect
import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import audio_library as L  # noqa: E402
from audio_score import Stem, process, resolve_time  # noqa: E402

ROOT, PUBLIC, SR = L.ROOT, L.PUBLIC, L.SR
SFX_VERSION = "2"
DEFAULT_GAIN = {"ui": -15.0, "char": -14.0, "signal": -16.0, "data": -19.0, "mech": -15.0, "boot": -15.0, "compute": -19.0, "move": -15.0,
                "transition": -13.0, "hit": -12.0, "user": -15.0}
SPEECH_DUCK = {"ui": 1.5, "char": 1.5, "signal": 2.0, "data": 3.0, "mech": 2.0, "boot": 3.0, "compute": 3.0, "move": 2.5, "transition": 4.0, "hit": 4.0, "user": 3.0}
SPEECH_CAP = {"ui": -10.0, "char": -10.0}   # highest gain allowed while narration is speaking (others: -12)
SPEECH_CAP_DEFAULT = -12.0
MAX_GAIN = -4.0
MAX_PER_10S = 8
AMB_DEFAULT_LUFS = -32.0
AMB_BY_MOOD = {"tech_electronic": "amb_inside_chip", "calm_science": "amb_lab_hum", "retro_history": "amb_retro_room", "suspense": "amb_space_void",
               "cinematic_epic": "amb_space_void", "build_up": "amb_server_room"}
TRANSITIONS = ["move_whoosh_fast_01", "transition_sweep_up_01", "move_whoosh_slow_01", "transition_reverse_suck_01", "move_whoosh_fast_02", "move_swish_01"]
ACCENT_BY_MOOD = {
    "tech_electronic": ["signal_blip_01", "data_burst_01", "compute_accent_01", "signal_double_01", "data_packet_01", "compute_accent_03"],
    "calm_science": ["ui_select_01", "signal_ping_01", "ui_pop_01", "signal_blip_02", "ui_confirm_01"],
    "light_humor": ["ui_pop_01", "char_pop_in_01", "ui_toggle_01", "char_jump_01", "ui_select_01"],
    "suspense": ["signal_ping_01", "mech_click_01", "signal_chirp_down_01", "hit_soft_thud_01"],
    "retro_history": ["mech_click_01", "ui_tick_01", "mech_latch_01", "signal_blip_02", "ui_toggle_01"],
    "cinematic_epic": ["hit_soft_thud_01", "signal_ping_01", "mech_clunk_01", "compute_accent_02"],
    "build_up": ["signal_chirp_up_01", "data_burst_02", "compute_accent_02", "signal_double_01"],
    "outro_summary": ["ui_confirm_01", "hit_sparkle_chime_01", "ui_select_01", "signal_ping_01"],
}


def speech_spans(tl: dict, merge_gap: float = 0.25) -> list[tuple[float, float]]:
    """旁白實際在說話的區段（逐字時間；沒有逐字資料的句子用整句）。相距小於 merge_gap 的合併。"""
    spans: list[tuple[float, float]] = []
    for line in tl.get("lines", []):
        if line.get("estimated"):
            continue
        words = []
        try:
            meta = json.loads((PUBLIC / Path(line.get("sourceAudio") or line["audio"]).with_suffix(".json")).read_text(encoding="utf-8"))
            words = [b for b in meta.get("boundaries") or [] if b.get("type") == "WordBoundary"]
        except (OSError, json.JSONDecodeError, KeyError):
            pass
        k = float(line.get("tempo") or 1.0)
        if words:
            spans += [(line["start"] + w["start"] / k, min(line["end"], line["start"] + w["end"] / k)) for w in words]
        else:
            spans.append((line["start"], line["end"]))
    spans.sort()
    merged: list[list[float]] = []
    for s, e in spans:
        if merged and s - merged[-1][1] < merge_gap:
            merged[-1][1] = max(merged[-1][1], e)
        else:
            merged.append([s, e])
    return [(s, e) for s, e in merged]


def overlap(spans: list[tuple[float, float]], a: float, b: float) -> float:
    """[a,b] 與說話區段重疊的秒數。"""
    i = bisect.bisect_left(spans, (a, a)) - 1
    tot = 0.0
    for s, e in spans[max(0, i):]:
        if s >= b:
            break
        tot += max(0.0, min(b, e) - max(a, s))
    return tot


def nearest_gap_edge(spans: list[tuple[float, float]], t: float) -> float | None:
    """t 在說話中時，最近的停頓邊界（說話區段的頭或尾）；不在說話中回傳 None。"""
    for s, e in spans:
        if s <= t <= e:
            return s - 0.02 if (t - s) <= (e - t) else e + 0.02
        if s > t:
            break
    return None


def auto_cues(tl: dict, nar: dict | None, moods: dict[str, str]) -> list[dict]:
    """沒有規劃時的保守音效：換幕、錨點提示（間隔 ≥ 2.5 秒、輪替不重複）、角色開口、片尾鐘聲。"""
    fps = tl["fps"]
    total = tl["totalFrames"] / fps
    scenes = tl.get("scenes") or []
    out: list[dict] = []
    for i, s in enumerate(scenes[1:]):
        out.append({"time": s["startFrame"] / fps, "id": TRANSITIONS[i % len(TRANSITIONS)], "scene": s["id"], "at": "start", "source": "auto-transition", "gain": -17.0, "prio": 2})
    last, rot, prev_id = -9.0, {}, None
    for s in scenes:
        pal = ACCENT_BY_MOOD.get(moods.get(s["id"], "calm_science"), ACCENT_BY_MOOD["calm_science"])
        s0, s1 = s["startFrame"] / fps, s["endFrame"] / fps
        for name, a in sorted(s.get("anchors", {}).items(), key=lambda kv: kv[1]["time"]):
            t = a["time"]
            if t - last < 2.5 or t - s0 < 0.8 or s1 - t < 0.8:
                continue
            k = rot.get(s["id"], 0)
            sid = pal[k % len(pal)]
            if sid == prev_id:
                k += 1
                sid = pal[k % len(pal)]
            rot[s["id"]] = k + 1
            out.append({"time": t, "id": sid, "scene": s["id"], "at": name, "source": "auto-anchor", "prio": 1})
            last, prev_id = t, sid
    # a tiny blip just before a character starts talking (lands in the pause before the line)
    speakers: dict[str, int] = {}
    prev_sp = None
    lines = {l["id"]: l for l in tl.get("lines", [])}
    for sc in (nar or {}).get("scenes", []):
        for ln in sc.get("lines", []):
            sp = ln.get("speaker")
            if sp and sp != prev_sp and ln["id"] in lines:
                idx = speakers.setdefault(sp, len(speakers))
                out.append({"time": lines[ln["id"]]["start"] - 0.06, "id": f"char_talk_{idx % 5 + 1:02d}", "scene": sc["id"], "at": None, "source": "auto-speaker",
                            "gain": -19.0, "prio": 0, "note": f"角色 {sp} 開口"})
            prev_sp = sp
    if total > 8:
        out.append({"time": max(0.0, total - 3.2), "id": "hit_brand_chime_01", "scene": scenes[-1]["id"] if scenes else None, "at": "end", "source": "auto-end", "gain": -14.0, "prio": 3})
    return out


def plan_cues(tl: dict, plan: dict, lib: dict, warn) -> list[dict]:
    out = []
    for n, e in enumerate(plan.get("sfx") or []):
        t = resolve_time(tl, e)
        if e.get("id") not in lib or lib[e["id"]]["kind"] != "sfx":
            warn(f"規劃的音效 #{n + 1}：素材庫沒有「{e.get('id')}」，已略過")
            continue
        if t is None:
            warn(f"規劃的音效 #{n + 1}（{e.get('id')}）：找不到幕 {e.get('scene')} 的錨點「{e.get('at')}」，已略過")
            continue
        out.append({"time": t, "id": e["id"], "scene": e.get("scene"), "at": e.get("at") if e.get("at") else ("time" if "time" in e else "start"),
                    "source": "plan", "gain": e.get("gain"), "pan": float(e.get("pan") or 0.0), "snap": bool(e.get("snap")), "duration": e.get("duration"),
                    "note": e.get("note"), "prio": 5})
    return out


def _pan_gain(pcm: array.array, gain: float, pan: float) -> array.array:
    if abs(pan) < 1e-3:
        return array.array("h", [int(v * gain) for v in pcm]) if abs(gain - 1) > 1e-6 else pcm
    gl = gain * math.cos((pan + 1) * math.pi / 4) * math.sqrt(2)
    gr = gain * math.sin((pan + 1) * math.pi / 4) * math.sqrt(2)
    out = array.array("h", pcm)
    out[0::2] = array.array("h", [max(-32768, min(32767, int(v * gl))) for v in pcm[0::2]])
    out[1::2] = array.array("h", [max(-32768, min(32767, int(v * gr))) for v in pcm[1::2]])
    return out


def build(tl: dict, nar: dict | None, plan: dict | None, lib: dict[str, dict], score: dict | None, out_sfx: Path | None, out_amb: Path | None,
          log=print) -> dict:
    """回傳 {"cues": [...], "warnings": [...], "stats": {...}}；out_* 有給就寫出音軌。"""
    fps = tl["fps"]
    total = tl["totalFrames"] / fps
    frames = int(round(total * SR))
    spans = speech_spans(tl)
    warnings: list[str] = []
    moods = {m["scene"]: m["mood"] for m in (score or {}).get("moods", [])}
    has_plan_sfx = plan is not None and "sfx" in plan
    raw = plan_cues(tl, plan, lib, warnings.append) if has_plan_sfx else auto_cues(tl, nar, moods)
    for h in (score or {}).get("hits", []):
        if h.get("accent") in lib and not any(abs(c["time"] - h["time"]) < 0.25 and c["source"] == "plan" for c in raw):
            raw.append({"time": h["time"], "id": h["accent"], "scene": h.get("scene"), "at": h.get("at"), "source": "score-hit", "prio": 4,
                        "note": f"配樂重點（{h.get('kind')}）"})
    raw = [c for c in raw if c["id"] in lib and lib[c["id"]]["kind"] == "sfx" and L.has_license(lib[c["id"]])]
    # ---- snap, speech-aware gain
    cues = []
    for c in raw:
        it = lib[c["id"]]
        cat = it.get("category") or "user"
        t = c["time"]
        shifted = 0.0
        if c.get("snap"):
            edge = nearest_gap_edge(spans, t)
            if edge is not None and abs(edge - t) <= 0.12:
                shifted, t = edge - t, edge
        onset = float(it.get("onsetMs") or 0.0) / 1000.0
        dur = float(c.get("duration") or it.get("seconds") or 0.5) if it.get("loop") else float(it.get("seconds") or 0.5)
        start = t - onset
        gain = float(c["gain"]) if isinstance(c.get("gain"), (int, float)) else DEFAULT_GAIN.get(cat, -15.0)
        # the audible core of the sound: from a little before the hit to ~0.5 s after it (tails are quiet)
        core0, core1 = max(start, t - 0.15), min(start + dur, t + 0.5)
        ov = overlap(spans, core0, core1) / max(1e-3, core1 - core0)
        under = ov > 0.25
        if under:
            gain = min(gain - SPEECH_DUCK.get(cat, 5.0) * min(1.0, ov * 1.5), SPEECH_CAP.get(cat, SPEECH_CAP_DEFAULT))
        gain = min(gain, MAX_GAIN)
        cues.append({**c, "time": t, "start": start, "dur": dur, "gainDb": round(gain, 2), "category": cat, "underSpeech": under, "shiftedMs": round(shifted * 1000, 1),
                     "onsetMs": float(it.get("onsetMs") or 0.0), "align": it.get("align", "onset"), "loop": bool(it.get("loop"))})
    # ---- density: same sound twice within 80 ms → keep one; more than MAX_PER_10S in any 10 s → drop lowest priority (never plan cues)
    cues.sort(key=lambda c: (c["time"], -c["prio"]))
    kept: list[dict] = []
    dropped = 0
    for c in cues:
        if any(k["id"] == c["id"] and abs(k["time"] - c["time"]) < 0.08 for k in kept[-6:]):
            dropped += 1
            continue
        kept.append(c)
    changed = True
    while changed:
        changed = False
        times = [c["time"] for c in kept]
        for i, c in enumerate(kept):
            j = bisect.bisect_right(times, c["time"] + 10.0)
            if j - i > MAX_PER_10S:
                win = [k for k in kept[i:j] if k["prio"] < 5]
                if not win:
                    continue
                victim = min(win, key=lambda k: (k["prio"], -k["time"]))
                kept.remove(victim)
                dropped += 1
                changed = True
                break
    n_plan_dense = 0
    times = [c["time"] for c in kept]
    for i, c in enumerate(kept):
        if bisect.bisect_right(times, c["time"] + 10.0) - i > MAX_PER_10S:
            n_plan_dense += 1
    if n_plan_dense:
        warnings.append(f"規劃的音效有 {n_plan_dense} 處密度超過每 10 秒 {MAX_PER_10S} 個（規劃的音效不會被自動刪除）")
    # ---- render SFX stem
    sfx = Stem(frames)
    pcm_cache: dict[str, array.array] = {}
    sheet: list[dict] = []
    for c in kept:
        it = lib[c["id"]]
        if c["id"] not in pcm_cache:
            pcm_cache[c["id"]] = L.item_pcm(it)
        clip = pcm_cache[c["id"]]
        fo = 0
        if c["loop"]:
            n = int(round(c["dur"] * SR))
            reps = -(-n * 2 // max(2, len(clip)))
            clip = (clip * reps)[: n * 2]
            fo = min(n // 2, int(0.08 * SR))
        pos = int(round(c["start"] * SR))
        g = L.lin(c["gainDb"])
        pan = float(c.get("pan") or 0.0)
        key = (c["id"], c["gainDb"], round(pan, 2), c["loop"] and c["dur"])
        if key not in pcm_cache:
            pcm_cache[key] = _pan_gain(clip, g, pan)
        sfx.add(pos, pcm_cache[key], fade_in=min(len(clip) // 4, int(0.03 * SR)) if c["loop"] else 0, fade_out=fo)
        sheet.append({"kind": "hit" if c["source"] == "score-hit" else "sfx", "id": c["id"], "file": it["file"], "category": c["category"],
                      "time": round(c["time"], 4), "start": round(c["start"], 4), "onsetMs": c["onsetMs"], "align": c["align"], "gainDb": c["gainDb"],
                      "pan": pan, "scene": c.get("scene"), "anchor": c.get("at"), "source": c["source"], "underSpeech": c["underSpeech"],
                      "shiftedMs": c["shiftedMs"], "seconds": round(c["dur"], 3), "note": c.get("note"),
                      "syncCheck": bool(c["align"] == "onset" and not c["loop"])})
    if out_sfx is not None:
        L.write_wav(out_sfx, sfx.pcm)
    # ---- ambience
    amb = Stem(frames)
    entries = []
    if plan is not None and "ambience" in plan:
        for e in plan.get("ambience") or []:
            sc = next((s for s in tl.get("scenes", []) if s["id"] == e.get("scene")), None)
            if e.get("id") not in lib or lib[e["id"]]["kind"] != "ambience":
                warnings.append(f"規劃的環境音：素材庫沒有「{e.get('id')}」，已略過")
                continue
            a, b = (sc["startFrame"] / fps, sc["endFrame"] / fps) if sc else (0.0, total)
            entries.append({"id": e["id"], "start": a, "end": b, "lufs": float(e["gain"]) if isinstance(e.get("gain"), (int, float)) else AMB_DEFAULT_LUFS,
                            "scene": e.get("scene"), "source": "plan"})
    else:
        for s in tl.get("scenes", []):
            aid = AMB_BY_MOOD.get(moods.get(s["id"], ""))
            if aid in lib:
                entries.append({"id": aid, "start": s["startFrame"] / fps, "end": s["endFrame"] / fps, "lufs": AMB_DEFAULT_LUFS, "scene": s["id"], "source": "auto"})
    merged: list[dict] = []
    for e in sorted(entries, key=lambda x: x["start"]):
        if merged and merged[-1]["id"] == e["id"] and abs(merged[-1]["end"] - e["start"]) < 0.05 and merged[-1]["lufs"] == e["lufs"]:
            merged[-1]["end"] = e["end"]
            merged[-1]["scenes"].append(e["scene"])
        else:
            merged.append({**e, "scenes": [e["scene"]]})
    for e in merged:
        it = lib[e["id"]]
        gain_db = min(6.0, e["lufs"] - float(it.get("lufs") or L.MUSIC_REF_LUFS))
        loop = process(L.item_pcm(it), 1.0, gain_db)
        fade = 1.2
        a = max(0.0, e["start"] - fade / 2)
        b = min(total, e["end"] + fade / 2)
        n = int(round((b - a) * SR))
        reps = -(-n * 2 // max(2, len(loop)))
        amb.add(int(round(a * SR)), (loop * reps)[: n * 2], fade_in=int(fade * SR), fade_out=int(fade * SR))
        sheet.append({"kind": "ambience", "id": e["id"], "file": it["file"], "category": "ambience", "time": round(e["start"], 3), "end": round(e["end"], 3),
                      "gainDb": round(gain_db, 2), "targetLufs": e["lufs"], "scene": e["scenes"][0], "scenes": e["scenes"], "anchor": "start", "source": e["source"]})
    if out_amb is not None:
        L.write_wav(out_amb, amb.pcm)
    sheet.sort(key=lambda c: c["time"])
    by_cat: dict[str, int] = {}
    for c in sheet:
        by_cat[c["category"]] = by_cat.get(c["category"], 0) + 1
    n_sfx = sum(1 for c in sheet if c["kind"] != "ambience")
    return {"version": 1, "seq": tl.get("id"), "duration": round(total, 3), "source": "plan" if has_plan_sfx else "auto", "cues": sheet, "warnings": warnings,
            "stats": {"sfx": n_sfx, "ambience": len(merged), "distinctSfx": len({c["id"] for c in sheet if c["kind"] != "ambience"}), "byCategory": by_cat,
                      "underSpeech": sum(1 for c in sheet if c.get("underSpeech")), "droppedByDensity": dropped,
                      "per10s": round(n_sfx / max(1.0, total) * 10, 2)},
            "licenses": {i: lib[i].get("license") for i in sorted({c["id"] for c in sheet})}}


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--seq", required=True)
    ap.add_argument("--src", default="src")
    ap.add_argument("--mix-name", default=None)
    ap.add_argument("--plan", default=None)
    a = ap.parse_args()
    try:
        src = ROOT / a.src
        name = a.mix_name or a.seq
        tl = json.loads((src / "data" / "timeline.generated.json").read_text(encoding="utf-8"))[a.seq]
        try:
            nar = json.loads((src / "data" / "narration.json").read_text(encoding="utf-8"))["sequences"].get(a.seq)
        except OSError:
            nar = None
        pp = Path(a.plan) if a.plan else src / "data" / "audio" / f"{a.seq}.json"
        plan = json.loads(pp.read_text(encoding="utf-8")) if pp.is_file() else None
        sp = ROOT / "out" / "audio" / f"{name}.score.json"
        score = json.loads(sp.read_text(encoding="utf-8")) if sp.is_file() else None
        od = ROOT / "out" / "audio"
        rep = build(tl, nar, plan, L.load_library(), score, od / f"{name}.sfx.wav", od / f"{name}.ambience.wav")
        (od / f"{name}.cues.json").write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"音效 {rep['stats']['sfx']} 個（{rep['stats']['distinctSfx']} 種），環境音 {rep['stats']['ambience']} 段 → {od / (name + '.cues.json')}")
        for w in rep["warnings"]:
            print(f"   ! {w}")
        return 0
    except (L.AudioError, KeyError, OSError) as e:
        print(f"[錯誤] {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
