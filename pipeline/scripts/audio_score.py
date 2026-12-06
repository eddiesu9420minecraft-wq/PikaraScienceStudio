"""
配樂引擎（v0.4.0）：python scripts/audio_score.py --seq ep17 [--src src] [--mix-name X] [--seed N] [--reselect] [--plan 檔] [--bgm 檔] [--dry-run]

  每一幕的情緒（audio_mood.py）→ 相鄰同情緒的幕合併成「配樂段」（cue）→ 每段從素材庫選一首：
    情緒相符、能量接近強度、同一集內該情緒的曲目用完之前不重複、相鄰兩段一定不同首；--seed 決定選擇，--reselect 換一組。
  小節對齊：微調速度（預設 ≤ ±4 %）讓段落邊界（換幕）剛好落在小節線；重點畫面（hits）落在重拍／拍點上。
  段落銜接：同類情緒用對齊小節的等功率交叉淡化（1.5–3 秒）；情緒反差大時，前一首用「寫好的結尾」收掉、下一首用前奏進來。
  片尾：最後一首用寫好的結尾（終止和弦＋殘響）自然收掉，不硬切。
  輸出：BGM 軌 WAV（未 ducking）＋ out/audio/<mixname>.score.json（選曲、速度、小節格線、交叉淡化、重點對齊誤差、情緒理由）。

速度微調用重新取樣（時間精確、沒有 WSOLA 的拍點抖動；±4 % ≈ ±68 音分）。PIKARA_BGM_STRETCH=atempo 可改用 ffmpeg atempo（保留音高）。
"""
from __future__ import annotations

import argparse
import array
import json
import math
import os
import random
import re
import subprocess
import sys
import zlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import audio_library as L  # noqa: E402
import audio_mood  # noqa: E402
import style_profiles  # noqa: E402

ROOT = L.ROOT
SR = L.SR
MAX_STRETCH = 0.04
LONG_CUE_PART = 85.0
MAX_CUE_SECONDS = 110.0   # a longer run of same-mood scenes is split (at scene cuts) so one loop never carries minutes
XFADE_MIN, XFADE_MAX = 1.5, 3.0
HIT_NAME = re.compile(r"^(hit|reveal|key)", re.I)
ACCENTS = {"impact": ["hit_soft_boom_01", "hit_deep_impact_01", "hit_soft_thud_01"], "riser": ["transition_sweep_up_01", "transition_riser_tonal_01", "hit_cymbal_swell_01"],
           "drop": ["transition_sub_drop_01", "transition_sweep_down_01"]}
SCORE_VERSION = "3"


# ---------------- PCM helpers ----------------

def process(pcm: array.array, tempo: float = 1.0, gain_db: float = 0.0) -> array.array:
    """速度（tempo>1＝變快）與增益，經 ffmpeg 管線；輸出長度 ≈ 輸入 / tempo。"""
    if abs(tempo - 1) < 1e-6 and abs(gain_db) < 1e-3:
        return pcm
    af = []
    if abs(tempo - 1) >= 1e-6:
        if os.environ.get("PIKARA_BGM_STRETCH") == "atempo":
            af.append(f"atempo={tempo:.8f}")
        else:
            af.append(f"asetrate={SR * tempo:.4f},aresample={SR}")
    if abs(gain_db) >= 1e-3:
        af.append(f"volume={gain_db:.3f}dB")
    r = subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", "-v", "error", "-f", "s16le", "-ar", str(SR), "-ac", "2", "-i", "-", "-af", ",".join(af),
                        "-f", "s16le", "-acodec", "pcm_s16le", "-ar", str(SR), "-ac", "2", "-"], input=pcm.tobytes(), capture_output=True)
    if r.returncode != 0:
        raise L.AudioError(f"ffmpeg 速度處理失敗：{r.stderr.decode('utf-8', 'replace')[-400:]}")
    out = array.array("h")
    out.frombytes(r.stdout[: len(r.stdout) // 4 * 4])
    return out


def fit_len(pcm: array.array, frames: int) -> array.array:
    if len(pcm) >= frames * 2:
        return pcm[: frames * 2]
    out = array.array("h", pcm)
    out.extend(array.array("h", bytes((frames * 2 - len(pcm)) * 2)))
    return out


class Stem:
    """整集長度的立體聲 s16 緩衝區。沒有重疊的區段直接寫入（快），重疊處逐樣本相加。"""

    def __init__(self, frames: int):
        self.frames = frames
        self.pcm = array.array("h", bytes(frames * 4))
        self.used: list[tuple[int, int]] = []

    def _free(self, a: int, b: int) -> bool:
        return all(b <= u0 or a >= u1 for u0, u1 in self.used)

    def _mix(self, a: int, src: array.array, s0: int, n: int, gains: list[float] | None) -> None:
        if n <= 0:
            return
        d = self.pcm[a * 2:(a + n) * 2]
        s = src[s0 * 2:(s0 + n) * 2]
        if gains is None:
            res = [x + y for x, y in zip(d, s)]
        else:
            res = [x + int(y * gains[k >> 1]) for k, (x, y) in enumerate(zip(d, s))]
        self.pcm[a * 2:(a + n) * 2] = array.array("h", [32767 if v > 32767 else (-32768 if v < -32768 else v) for v in res])

    def add(self, pos: int, src: array.array, fade_in: int = 0, fade_out: int = 0, gain: float = 1.0) -> None:
        """把 src（交錯立體聲）放到 pos（幀）。fade_in／fade_out 為等功率淡入淡出的幀數。"""
        n = len(src) // 2
        s0 = 0
        if pos < 0:
            s0, n, pos = -pos, n + pos, 0
            fade_in = max(0, fade_in - s0)
        if pos + n > self.frames:
            n = self.frames - pos
        if n <= 0:
            return
        fade_in, fade_out = min(fade_in, n), min(fade_out, n)
        if fade_in + fade_out > n:
            fade_out = n - fade_in
        hp = math.pi / 2
        if fade_in:
            self._mix(pos, src, s0, fade_in, [gain * math.sin(hp * (k + 0.5) / fade_in) for k in range(fade_in)])
        mid = n - fade_in - fade_out
        if mid > 0:
            a = pos + fade_in
            if gain == 1.0 and self._free(a, a + mid):
                self.pcm[a * 2:(a + mid) * 2] = src[(s0 + fade_in) * 2:(s0 + fade_in + mid) * 2]
            else:
                self._mix(a, src, s0 + fade_in, mid, None if gain == 1.0 else [gain] * mid)
        if fade_out:
            self._mix(pos + n - fade_out, src, s0 + n - fade_out, fade_out, [gain * math.cos(hp * (k + 0.5) / fade_out) for k in range(fade_out)])
        self.used.append((pos, pos + n))


# ---------------- tracks ----------------

def prepare_user_track(path: Path, item: dict | None = None) -> dict:
    """使用者音樂（--bgm 或匯入的素材）：估計 BPM 與重拍，取整數小節的循環主體；沒有寫好的結尾，收尾用淡出。"""
    info = item or {}
    if info.get("bpm") is None or "firstDownbeat" not in info:
        t = L.estimate_tempo(path)
        info = {**info, "bpm": t.get("bpm"), "bpmConfidence": t.get("confidence", 0), "firstDownbeat": t.get("firstDownbeat", 0.0)}
    if "lufs" not in info:
        info["lufs"] = L.ebur128(path)[0]
    pcm = L.decode(path)
    n = len(pcm) // 2
    tr = {"id": info.get("id") or f"user:{path.name}", "kind": "music", "title": info.get("title") or path.stem, "mood": info.get("mood") or list(L.MOODS),
          "beatsPerBar": 4, "phraseBars": 4, "playMode": "loop", "holdBars": 0, "energy": info.get("energy", 0.5), "lufs": info.get("lufs", L.MUSIC_REF_LUFS),
          "key": info.get("key"), "license": info.get("license"), "_user": True, "file": info.get("file") or str(path)}
    conf = float(info.get("bpmConfidence") or 0)
    bpm = info.get("bpm")
    if bpm and conf >= 0.3 and n > SR * 8:
        bar = 240.0 / bpm
        fd = float(info.get("firstDownbeat") or 0.0) % bar
        nb = int((n / SR - fd - 0.25) / bar)
        nb = nb // 4 * 4 if nb >= 4 else nb
        if nb >= 1:
            a, m = int(round(fd * SR)), int(round(nb * bar * SR))
            body = pcm[a * 2:(a + m) * 2]
            xf = min(int(0.2 * SR), n - a - m)
            if xf > 64:  # make the wrap continuous: the head starts as "what followed the body" and morphs into the real head
                post = pcm[(a + m) * 2:(a + m + xf) * 2]
                head = [int(post[k] * (1 - (k >> 1) / xf) + body[k] * ((k >> 1) / xf)) for k in range(xf * 2)]
                body[: xf * 2] = array.array("h", head)
            tr.update({"bpm": bpm, "bars": nb, "bodySamples": m, "bodySeconds": m / SR, "_pcm": {"body": body}, "free": False, "bpmConfidence": conf})
            return tr
    xf = min(int(0.03 * SR), n // 4)  # free-time loop: short fades at both ends so the wrap never clicks
    for k in range(xf * 2):
        g = (k >> 1) / xf
        pcm[k] = int(pcm[k] * g)
        pcm[-1 - k] = int(pcm[-1 - k] * g)
    tr.update({"bpm": 240.0 / (n / SR), "bars": 1, "bodySamples": n, "bodySeconds": n / SR, "_pcm": {"body": pcm}, "free": True, "bpmConfidence": conf})
    return tr


class Tracks:
    def __init__(self, lib: dict[str, dict]):
        self.lib = lib
        self.cache: dict[str, dict] = {}

    def get(self, tid: str) -> dict:
        if tid in self.cache:
            return self.cache[tid]
        it = self.lib[tid]
        if it.get("_pcm"):
            tr = it
        elif it.get("_user") or not it.get("bars"):
            tr = prepare_user_track(L.item_path(it), it)
            tr["id"] = it["id"]
        else:
            tr = dict(it)
            tr["_pcm"] = {"body": L.item_pcm(it)}
            for part in ("intro", "end"):
                if it.get(part):
                    tr["_pcm"][part] = L.item_pcm(it, part)
            tr["free"] = False
        self.cache[tid] = tr
        return tr


# ---------------- cues, selection ----------------

def scene_hits(tl: dict, plan: dict | None) -> list[dict]:
    """重點畫面時間：規劃的 bgm.hits，否則每幕第一個名稱像 hit*/reveal*/key* 的錨點。"""
    sc = {s["id"]: s for s in tl.get("scenes", [])}
    fps = tl["fps"]
    out = []
    ph = ((plan or {}).get("bgm") or {}).get("hits")
    if ph:
        for h in ph:
            t = resolve_time(tl, h)
            if t is not None:
                out.append({"time": t, "scene": h.get("scene"), "at": h.get("at"), "kind": h.get("kind", "impact"), "source": "plan"})
    elif plan is None or "bgm" not in plan:
        for s in tl.get("scenes", []):
            for name, a in s.get("anchors", {}).items():
                if HIT_NAME.match(name):
                    out.append({"time": a["time"], "scene": s["id"], "at": name, "kind": "impact", "source": "auto"})
                    break
    return sorted(out, key=lambda h: h["time"])


def resolve_time(tl: dict, e: dict) -> float | None:
    """規劃項目 → 絕對秒數。at＝錨點名／"start"／"end"；或 time＝相對於該幕開始的秒數；再加 offset。找不到回傳 None。"""
    fps = tl["fps"]
    sc = next((s for s in tl.get("scenes", []) if s["id"] == e.get("scene")), None)
    off = float(e.get("offset") or 0)
    at = e.get("at")
    if sc is None:
        if at and at in tl.get("anchors", {}):
            return tl["anchors"][at]["time"] + off
        if isinstance(e.get("time"), (int, float)) and not e.get("scene"):
            return float(e["time"]) + off
        return None
    s0, s1 = sc["startFrame"] / fps, sc["endFrame"] / fps
    if isinstance(e.get("time"), (int, float)) and at in (None, ""):
        return s0 + float(e["time"]) + off
    if at in (None, "", "start"):
        return s0 + off
    if at == "end":
        return s1 + off
    a = sc.get("anchors", {}).get(at) or tl.get("anchors", {}).get(at)
    return a["time"] + off if a else None


def build_cues(tl: dict, moods: list[dict]) -> list[dict]:
    fps = tl["fps"]
    total = tl["totalFrames"] / fps
    scenes = tl.get("scenes") or []
    if not scenes:
        m = moods[0] if moods else {"mood": "calm_science", "intensity": 0.3, "source": "default", "reasons": ["沒有分幕：整段使用平靜科普"]}
        return [{"mood": m["mood"], "intensity": m["intensity"], "scenes": [], "start": 0.0, "end": total, "silence": False, "track": m.get("track")}]
    cues: list[dict] = []
    for sc, m in zip(scenes, moods):
        s0, s1 = sc["startFrame"] / fps, sc["endFrame"] / fps
        c = cues[-1] if cues else None
        if (c and c["mood"] == m["mood"] and c["silence"] == m.get("silence", False) and c.get("track") == m.get("track")
                and (s1 - c["start"]) <= MAX_CUE_SECONDS):
            c["scenes"].append(sc["id"])
            c["_w"].append((m["intensity"], s1 - s0))
            c["end"] = s1
        else:
            cues.append({"mood": m["mood"], "scenes": [sc["id"]], "start": s0, "end": s1, "silence": bool(m.get("silence")), "track": m.get("track"),
                         "_w": [(m["intensity"], s1 - s0)]})
    for c in cues:
        w = c.pop("_w")
        c["intensity"] = round(sum(a * b for a, b in w) / max(1e-6, sum(b for _, b in w)), 2)
    cues[0]["start"], cues[-1]["end"] = 0.0, total
    # one very long scene: change track part-way (at a pause between two lines) instead of looping one piece for minutes
    lines = [l for l in tl.get("lines", [])]
    gaps = [(a["end"] + b["start"]) / 2 for a, b in zip(lines, lines[1:]) if b["start"] - a["end"] >= 0.3]
    out: list[dict] = []
    for c in cues:
        d = c["end"] - c["start"]
        n = math.ceil(d / LONG_CUE_PART) if (d > MAX_CUE_SECONDS and not c["silence"] and not c.get("track")) else 1
        cuts = [c["start"]]
        for k in range(1, n):
            ideal = c["start"] + d * k / n
            near = [g for g in gaps if abs(g - ideal) <= 12 and g - cuts[-1] >= 30 and c["end"] - g >= 30]
            if near:
                cuts.append(round(min(near, key=lambda g: abs(g - ideal)), 3))
        cuts.append(c["end"])
        for k, (a, b) in enumerate(zip(cuts, cuts[1:])):
            out.append({**c, "start": a, "end": b, "part": k + 1 if len(cuts) > 2 else None})
    return out


def apply_style(moods: list[dict], style: str) -> list[dict]:
    """依影片風格調整每一幕的配樂情緒與強度（例：紀錄片沒有「輕鬆幽默」的配樂，改用科技電子）。"""
    out = []
    for m in moods:
        nm = style_profiles.map_mood(m["mood"], style)
        x = {**m, "mood": nm, "intensity": round(min(1.0, max(0.0, float(m.get("intensity", 0.5)) + style_profiles.INTENSITY_SHIFT.get(style, 0.0))), 3)}
        if nm != m["mood"]:
            x["styleNote"] = f"{style}：{L.MOOD_ZH.get(m['mood'], m['mood'])} → {L.MOOD_ZH.get(nm, nm)}"
        out.append(x)
    return out


def select_tracks(cues: list[dict], lib: dict[str, dict], seed: int, iteration: int = 0, style: str = "cartoon") -> list[str | None]:
    """每段選一首。同情緒的曲目用完才重複；相鄰兩段不同首；固定 seed＋iteration 結果固定。
    style：紀錄片／電影感不使用帶有兒童教材特徵的曲目（style_profiles.CHILDISH_TAGS）。"""
    rng = random.Random(f"{seed}:{iteration}")
    pools: dict[str, list[dict]] = {}
    for it in lib.values():
        if it["kind"] == "music" and L.has_license(it) and style_profiles.music_allowed(it, style):
            for m in it.get("mood") or []:
                pools.setdefault(m, []).append(it)
    used: dict[str, set] = {}
    out: list[str | None] = []
    prev = None
    for c in cues:
        if c["silence"]:
            out.append(None)
            prev = None
            continue
        if c.get("track") and c["track"] in lib and lib[c["track"]]["kind"] == "music":
            c["selectReason"] = "規劃指定曲目"
            out.append(c["track"])
            prev = c["track"]
            continue
        pool = sorted(pools.get(c["mood"]) or [], key=lambda i: i["id"])
        note = ""
        if not pool:
            pool = sorted(pools.get("calm_science") or [i for p in pools.values() for i in p], key=lambda i: i["id"])
            note = f"素材庫沒有「{c['mood']}」的曲目，改用其他情緒；"
        if not pool:
            out.append(None)
            c["selectReason"] = "素材庫沒有可用的音樂"
            continue
        u = used.setdefault(c["mood"], set())
        cand = [i for i in pool if i["id"] not in u and i["id"] != prev]
        if not cand:  # pool exhausted → start a new round (still never the same as the previous cue)
            u.clear()
            cand = [i for i in pool if i["id"] != prev] or pool
            note += "此情緒的曲目已全部用過，開始第二輪；"
        best = max(cand, key=lambda i: -abs(float(i.get("energy") or 0.5) - c["intensity"]) * 1.2 + rng.random() * 0.5)
        u.add(best["id"])
        c["selectReason"] = f"{note}情緒 {L.MOOD_ZH.get(c['mood'], c['mood'])}、強度 {c['intensity']:.2f} ↔ 曲目能量 {best.get('energy')}；候選 {len(cand)} 首"
        out.append(best["id"])
        prev = best["id"]
    return out


# ---------------- bar fitting ----------------

def fit_segments(points: list[float], bar: float, beat: float, max_stretch: float = MAX_STRETCH, hard_last: bool = True) -> tuple[list[dict], list[int]]:
    """points＝[起點重拍, 重點…, 終點]（秒）。每一段找整數小節（不行就整數拍）使速度倍率落在 ±max_stretch；
    辦不到的重點被放棄（回傳其索引），由前後兩段合併吸收。回傳 ([{start,end,beats,tempo,grid}], dropped)。"""
    segs: list[dict] = []
    dropped: list[int] = []
    p = points[0]
    i = 1
    while i < len(points):
        q = points[i]
        d = q - p
        last = i == len(points) - 1
        done = None
        if d > 1e-3:
            for unit, grid in ((bar, "bar"), (beat, "beat")):
                n = max(1, round(d / unit))
                s = n * unit / d
                if abs(s - 1) <= max_stretch + 1e-9:
                    done = {"start": p, "end": q, "beats": n * unit / beat, "tempo": s, "grid": grid}
                    break
        if done is None:
            if not last:
                dropped.append(i)
                i += 1
                continue
            # final boundary cannot land on the grid: keep natural tempo, the music is simply taken over there
            done = {"start": p, "end": q, "beats": max(0.0, d) / beat, "tempo": 1.0, "grid": "free"}
        segs.append(done)
        p = q
        i += 1
    return segs, dropped


def nearest_grid_offset(t: float, segs: list[dict], beat: float, bpb: int) -> tuple[float, str]:
    """t 與配樂實際格線的距離（秒，正＝音樂的拍點在 t 之後）：優先回報重拍，其次拍點。"""
    acc = 0.0
    for s in segs:
        if s["start"] - 1e-6 <= t <= s["end"] + 1e-6 and s["end"] > s["start"]:
            pos = acc + (t - s["start"]) / (s["end"] - s["start"]) * s["beats"]
            sec_per_beat = (s["end"] - s["start"]) / max(1e-9, s["beats"])
            db = (round(pos) - pos) * sec_per_beat
            dbar = (round(pos / bpb) * bpb - pos) * sec_per_beat
            return (dbar, "bar") if abs(dbar) <= 0.012 else (db, "beat")
        acc += s["beats"]
    return 0.0, "none"


# ---------------- rendering ----------------

def natural_body(tr: dict, beats: float, extra_frames: int) -> array.array:
    """依播放模式取出 beats 拍的主體（原速），後面多附 extra_frames 幀接續內容（供接點交叉淡化）。"""
    body = tr["_pcm"]["body"]
    nb = len(body) // 2
    bpb = tr.get("beatsPerBar", 4)
    total_beats = tr["bars"] * bpb
    spb = nb / total_beats  # frames per beat (float)
    need = int(round(beats * spb))

    def loop_from(start_f: int, frames: int, lo: int = 0, hi: int = nb) -> array.array:
        out = array.array("h")
        pos = start_f
        while frames > 0:
            take = min(frames, hi - pos)
            out.extend(body[pos * 2:(pos + take) * 2])
            frames -= take
            pos = lo
        return out

    if tr.get("playMode") == "rise" and tr.get("holdBars"):
        hold_f = int(round(tr["holdBars"] * bpb * spb))
        rise_f = nb - hold_f
        if need >= rise_f:
            h = need - rise_f
            start = (-h) % hold_f
            out = loop_from(start, h, 0, hold_f) if h else array.array("h")
            out.extend(body[hold_f * 2:])
        else:
            out = body[(nb - need) * 2:]
        end = tr["_pcm"].get("end")
        out.extend(fit_len(end, extra_frames) if end else array.array("h", bytes(extra_frames * 4)))
        return out
    return loop_from(0, need + extra_frames)


def render_cue(tr: dict, segs: list[dict], gain_db: float, pool: ThreadPoolExecutor) -> array.array:
    """把各段（各自的速度倍率）串成一條連續的 PCM，長度剛好等於各段時間總和；接點 5 ms 交叉淡化。"""
    body = tr["_pcm"]["body"]
    spb = (len(body) // 2) / (tr["bars"] * tr.get("beatsPerBar", 4))
    look = int(0.05 * SR)
    total_beats = sum(s["beats"] for s in segs)
    nat = natural_body(tr, total_beats, look * 2)
    jobs, acc = [], 0.0
    for s in segs:
        a = int(round(acc * spb))
        b = int(round((acc + s["beats"]) * spb))
        acc += s["beats"]
        jobs.append((nat[a * 2:(b + look) * 2], s["tempo"]))
    parts = list(pool.map(lambda j: process(j[0], j[1], gain_db), jobs))
    out = array.array("h")
    xf = int(0.005 * SR)
    t0 = segs[0]["start"]
    for k, (s, part) in enumerate(zip(segs, parts)):
        a = int(round((s["start"] - t0) * SR))
        n = int(round((s["end"] - t0) * SR)) - a
        part = fit_len(part, n + xf)
        if k and len(out) >= a * 2:
            # head of this part crossfades with the look-ahead tail kept from the previous one
            prev_tail = out[a * 2:(a + xf) * 2]
            del out[a * 2:]
            m = min(xf, len(prev_tail) // 2)
            for q in range(m * 2):
                g = (q >> 1) / m
                part[q] = int(prev_tail[q] * (1 - g) + part[q] * g)
        out.extend(part)
    n_total = int(round((segs[-1]["end"] - t0) * SR))
    return out[: n_total * 2]


def build_score(tl: dict, seq_nar: dict | None, plan: dict | None, lib: dict[str, dict], seed: int, iteration: int = 0, user_bgm: Path | None = None,
                out_wav: Path | None = None, log=print) -> dict:
    """主流程。回傳 score 報告（dict）；out_wav 有給就寫出 BGM 軌。"""
    fps = tl["fps"]
    total = tl["totalFrames"] / fps
    style = style_profiles.resolve(seq_nar, plan)
    moods = apply_style(audio_mood.analyze(seq_nar, tl, plan), style) if tl.get("scenes") else []
    log(f"   影片風格：{style_profiles.STYLE_ZH.get(style, style)}")
    lib = dict(lib)
    if user_bgm is not None:
        ut = prepare_user_track(user_bgm)
        lib[ut["id"]] = ut
        cues = [{"mood": "user", "intensity": 0.5, "scenes": [s["id"] for s in tl.get("scenes", [])], "start": 0.0, "end": total, "silence": False,
                 "track": ut["id"], "selectReason": "使用者提供的背景音樂（--bgm）"}]
        chosen: list[str | None] = [ut["id"]]
    else:
        cues = build_cues(tl, moods)
        chosen = select_tracks(cues, lib, seed, iteration, style)
    tracks = Tracks(lib)
    hits = scene_hits(tl, plan)
    stem = Stem(int(round(total * SR)))
    rep_cues, rep_trans, rep_hits = [], [], []
    acc_rot: dict[str, int] = {}
    workers = max(2, min(6, (os.cpu_count() or 4) // 2))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for ci, (c, tid) in enumerate(zip(cues, chosen)):
            if tid is None:
                rep_cues.append({"index": ci, "mood": c["mood"], "scenes": c["scenes"], "start": round(c["start"], 3), "end": round(c["end"], 3), "track": None,
                                 "silence": True, "reason": c.get("selectReason", "規劃指定此段不放配樂")})
                continue
            tr = tracks.get(tid)
            bpb = tr.get("beatsPerBar", 4)
            beat = 60.0 / tr["bpm"]
            bar = beat * bpb
            pcm = tr["_pcm"]
            first = ci == 0 or chosen[ci - 1] is None
            last = ci == len(cues) - 1
            nxt_silent = (not last) and chosen[ci + 1] is None
            prev_out = rep_cues[-1].get("out") if (rep_cues and not first) else None
            T0, T1 = c["start"], c["end"]
            intro = pcm.get("intro")
            intro_sec = len(intro) / 2 / SR if intro else 0.0
            T0d = T0 + (min(intro_sec, max(0.0, (T1 - T0) / 3)) if (first and intro) else 0.0)
            has_end = bool(pcm.get("end"))
            end_sec = len(pcm["end"]) / 2 / SR if has_end else 0.0
            end_bars_sec = (tr.get("end") or {}).get("bars", 2) * bar if has_end else 0.0
            if last or nxt_silent:
                # give the composed ending room to ring out completely (up to 9 s, at most 40 % of a short cue)
                lead = max(1.5, min(end_sec, 9.0, max(1.5, (T1 - T0) * 0.4))) if has_end else 0.0
                Te, out_mode = T1 - lead, ("end" if has_end else "fade")
            elif tr.get("playMode") == "rise" and has_end:
                Te, out_mode = T1, "hit"
            elif has_end and audio_mood.contrast(c["mood"], cues[ci + 1]["mood"]):
                Te, out_mode = T1 - max(1.5, min(3.0, end_bars_sec)), "tail"
            else:
                Te, out_mode = T1, "xfade"
            if Te - T0d < 2 * beat:
                Te = max(T0d + 0.1, Te)
            my_hits = [h for h in hits if T0d + 2 * bar < h["time"] < Te - 2 * bar]
            if tr.get("free"):
                segs, dropped = [{"start": T0d, "end": Te, "beats": (Te - T0d) / beat, "tempo": 1.0, "grid": "free"}], list(range(1, len(my_hits) + 1))
            else:
                segs, dropped = fit_segments([T0d] + [h["time"] for h in my_hits] + [Te], bar, beat)
            gain_db = (L.MUSIC_REF_LUFS - float(tr.get("lufs") or L.MUSIC_REF_LUFS)) + (c["intensity"] - 0.5) * 4.0 if c["mood"] != "user" else (L.MUSIC_REF_LUFS - float(tr.get("lufs") or L.MUSIC_REF_LUFS))
            gain_db = max(-12.0, min(12.0, gain_db))
            main = render_cue(tr, segs, gain_db, pool)
            p0 = int(round(T0d * SR))
            s_first, s_last = segs[0]["tempo"], segs[-1]["tempo"]
            # ---- entry
            xf_in = 0.0
            if prev_out == "hit":
                entry = "hit"
                fin = int(0.005 * SR)
            elif intro:
                ip = process(intro, s_first, gain_db)
                ilen = len(ip) // 2
                if first:
                    keep = int(round((T0d - T0) * SR))
                    ip = ip[max(0, ilen - keep) * 2:]
                    stem.add(p0 - len(ip) // 2, ip, fade_in=min(len(ip) // 2, int((0.35 if ci == 0 else 0.8) * SR)))
                    entry = "intro"
                else:
                    xf_in = min(ilen / SR, XFADE_MAX if prev_out == "xfade" else ilen / SR)
                    k = int(round(xf_in * SR))
                    stem.add(p0 - k, ip[(ilen - k) * 2:], fade_in=k)
                    entry = "xfade-in" if prev_out == "xfade" else "intro"
                fin = 0
            else:
                entry = "fade-in"
                fin = int((1.0 if first else XFADE_MIN) * SR)
            # ---- exit
            xf_out = 0.0
            fout = 0
            if out_mode == "xfade":
                xf_out = max(XFADE_MIN, min(XFADE_MAX, bar / s_last if bar / s_last >= XFADE_MIN else 2 * bar / s_last))
                fout = int(round(xf_out * SR))
            elif out_mode == "fade":
                fout = int(min(2.5, max(0.3, (Te - T0d) / 2)) * SR)
            stem.add(p0, main, fade_in=fin, fade_out=fout)
            if out_mode in ("end", "tail", "hit"):
                ep = process(pcm["end"], s_last, gain_db)
                pe = int(round(Te * SR))
                over = pe + len(ep) // 2 - stem.frames
                # the composed ending rings out by itself; only if it would run past the last frame is its tail faded
                stem.add(pe, ep, fade_out=int(min(1.5, max(0.3, (stem.frames - pe) / SR * 0.5)) * SR) if over > 0 else 0)
            # ---- report
            grid_bpm = [round(tr["bpm"] * s["tempo"], 3) for s in segs]
            rep_cues.append({
                "index": ci, "mood": c["mood"], "intensity": c["intensity"], "scenes": c["scenes"], "part": c.get("part"), "start": round(T0, 3), "end": round(T1, 3),
                "track": tid, "title": tr.get("title"), "key": tr.get("key"), "bpm": tr["bpm"], "user": bool(tr.get("_user")),
                "playMode": tr.get("playMode", "loop"), "reason": c.get("selectReason", ""), "gainDb": round(gain_db, 2),
                "firstDownbeat": round(T0d, 4), "bodyEnd": round(Te, 4), "entry": entry, "out": out_mode,
                "segments": [{"start": round(s["start"], 4), "end": round(s["end"], 4), "beats": round(s["beats"], 3), "bars": round(s["beats"] / bpb, 3),
                              "tempo": round(s["tempo"], 5), "stretchPct": round((s["tempo"] - 1) * 100, 2), "bpm": b, "grid": s["grid"]} for s, b in zip(segs, grid_bpm)],
                "bars": round(sum(s["beats"] for s in segs) / bpb, 2), "loops": round(sum(s["beats"] for s in segs) / bpb / tr["bars"], 2),
                "maxStretchPct": round(max(abs(s["tempo"] - 1) for s in segs) * 100, 2),
                "endTail": {"at": round(Te, 3), "seconds": round(end_sec / s_last, 3)} if out_mode in ("end", "tail", "hit") else None,
            })
            if not first:
                kind = {"xfade": "crossfade", "tail": "tail-into-intro", "hit": "hit"}.get(prev_out, prev_out)
                pr = rep_cues[-2]
                rep_trans.append({"time": round(T0, 3), "from": pr.get("track"), "to": tid, "type": kind,
                                  "fadeOut": [round(T0 - pr.get("_xf", 0.0), 3), round(T0, 3)] if prev_out == "xfade" else None,
                                  "fadeIn": [round(T0 - xf_in, 3), round(T0, 3)] if xf_in else None,
                                  "downbeatAt": round(T0d, 4), "onBarLine": pr["segments"][-1]["grid"] in ("bar",) if pr.get("segments") else False})
            rep_cues[-1]["_xf"] = xf_out
            for h in hits:
                if not (T0 <= h["time"] < T1 or (last and h["time"] >= T1)):
                    continue
                inside = h in my_hits
                off, grid = nearest_grid_offset(h["time"], segs, beat, bpb) if T0d <= h["time"] <= Te else (0.0, "none")
                kind = h.get("kind", "impact")
                poolk = ACCENTS.get(kind, ACCENTS["impact"])
                k = acc_rot.get(kind, 0)
                acc_rot[kind] = k + 1
                rep_hits.append({"time": round(h["time"], 3), "scene": h.get("scene"), "at": h.get("at"), "kind": kind, "source": h.get("source"),
                                 "cue": ci, "track": tid, "grid": grid, "beatOffsetMs": round(off * 1000, 1), "synced": bool(inside and grid == "bar"),
                                 "accent": poolk[k % len(poolk)]})
    for c in rep_cues:
        c.pop("_xf", None)
    if out_wav is not None:
        # last 20 ms: safety fade so the file can never end on a non-zero sample
        n = min(int(0.02 * SR), stem.frames)
        tail = stem.pcm[-n * 2:]
        stem.pcm[-n * 2:] = array.array("h", [int(v * (1 - (k >> 1) / n)) for k, v in enumerate(tail)])
        L.write_wav(out_wav, stem.pcm)
    used_ids = [c["track"] for c in rep_cues if c.get("track")]
    by_scene = []
    for c in rep_cues:
        for sid in c["scenes"] or [None]:
            sc = next((s for s in tl.get("scenes", []) if s["id"] == sid), None)
            by_scene.append({"scene": sid, "mood": c["mood"], "id": c.get("track"), "title": c.get("title"), "bpm": c.get("bpm"), "key": c.get("key"),
                             "start": round(max(c["start"], sc["startFrame"] / fps), 3) if sc else c["start"],
                             "end": round(min(c["end"], sc["endFrame"] / fps), 3) if sc else c["end"],
                             "reason": c.get("reason")})
    return {
        "version": 1, "seq": tl.get("id"), "duration": round(total, 3), "seed": seed, "iteration": iteration, "stretch": os.environ.get("PIKARA_BGM_STRETCH") or "resample",
        "userBgm": str(user_bgm) if user_bgm else None,
        "moods": moods, "cues": rep_cues, "tracks": by_scene, "transitions": rep_trans, "hits": rep_hits,
        "stats": {"cues": len(rep_cues), "distinctTracks": len(set(used_ids)), "distinctMoods": len({c["mood"] for c in rep_cues}),
                  "repeatedTracks": sorted({t for t in used_ids if used_ids.count(t) > 1}),
                  "adjacentRepeats": sum(1 for a, b in zip(used_ids, used_ids[1:]) if a == b),
                  "hitsSynced": sum(1 for h in rep_hits if h["synced"]), "hits": len(rep_hits),
                  "maxStretchPct": max([c.get("maxStretchPct", 0) for c in rep_cues] or [0])},
        "licenses": {t: (lib[t].get("license") if t in lib else None) for t in sorted(set(used_ids))},
    }


def default_seed(seq: str) -> int:
    return zlib.crc32(seq.encode("utf-8")) & 0x7FFFFFFF


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--seq", required=True)
    ap.add_argument("--src", default="src")
    ap.add_argument("--mix-name", default=None)
    ap.add_argument("--seed", type=int, default=None)
    ap.add_argument("--iteration", type=int, default=0)
    ap.add_argument("--reselect", action="store_true", help="換一組選曲（iteration＝上次 score.json 的值＋1）")
    ap.add_argument("--plan", default=None)
    ap.add_argument("--bgm", default=None)
    ap.add_argument("--out", default=None, help="BGM 軌 WAV（預設 out/audio/<mixname>.bgm.wav）")
    ap.add_argument("--dry-run", action="store_true", help="只選曲與排小節，不輸出音檔")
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
        rp = ROOT / "out" / "audio" / f"{name}.score.json"
        it = a.iteration
        if a.reselect and rp.is_file():
            it = int(json.loads(rp.read_text(encoding="utf-8")).get("iteration", 0)) + 1
        seed = a.seed if a.seed is not None else default_seed(a.seq)
        lib = L.load_library()
        if a.dry_run:
            style = style_profiles.resolve(nar, plan)
            moods = apply_style(audio_mood.analyze(nar, tl, plan), style)
            cues = build_cues(tl, moods)
            print(f"影片風格：{style_profiles.STYLE_ZH.get(style, style)}")
            for c, t in zip(cues, select_tracks(cues, lib, seed, it, style)):
                print(f"{c['start']:7.1f}–{c['end']:7.1f}s  {L.MOOD_ZH.get(c['mood'], c['mood'])}  強度 {c['intensity']:.2f}  → {t}  （{'、'.join(c['scenes'])}）")
            return 0
        out = Path(a.out) if a.out else ROOT / "out" / "audio" / f"{name}.bgm.wav"
        rep = build_score(tl, nar, plan, lib, seed, it, Path(a.bgm) if a.bgm else None, out)
        rp.parent.mkdir(parents=True, exist_ok=True)
        rp.write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
        for c in rep["cues"]:
            print(f"{c['start']:7.1f}–{c['end']:7.1f}s  {L.MOOD_ZH.get(c['mood'], c['mood'])} → {c.get('track')}  {c.get('bars', 0)} 小節  速度 {c.get('maxStretchPct', 0):+.1f}%  出場 {c.get('out')}")
        print(f"BGM 軌 → {out}；報告 → {rp}")
        return 0
    except (L.AudioError, KeyError, OSError) as e:
        print(f"[錯誤] {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
