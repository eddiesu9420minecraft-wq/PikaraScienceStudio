"""
音訊後製（v0.4.0 電影感混音）：
  python scripts/mix_audio.py --seq ep18 [--src src|src_cn] [--mix-name ep18_cn] [--bgm 我的音樂.mp3]
      [--stage all|voice|bgm|sfx|mix] [--reselect-bgm] [--seed N] [--gain voice=0,bgm=-2,sfx=+1,ambience=-3] [--save-gains]
      [--plan 檔] [--force] [--legacy]

四條獨立音軌（48 kHz 立體聲、整集長度）→ public/assets/audio/mix/_<mixname>/stems/{voice,bgm,sfx,ambience}.wav
  Voice     各句依時間軸排入 → 正規化到 -16 LUFS
  BGM       audio_score.py：依每一幕的情緒選曲、對齊小節、交叉淡化、寫好的結尾 → 旁白說話時自動壓低約 12 dB（停頓 ≥ 0.8 秒會回升）
  SFX       audio_sfx.py：依音訊規劃／錨點放置，打點對齊，說話時再降
  Ambience  環境音底噪，說話時壓得更深
母帶：四軌相加 → -16 LUFS（±0.5）→ 4 倍超取樣前視限幅 → 量測真峰值 ≤ -1.5 dBTP（不合格會自動再調整）
  → public/assets/audio/mix/<mixname>.wav，並把路徑寫回 <src>/data/timeline.generated.json 的 mix。
報告：out/audio/<mixname>.score.json（選曲）、.cues.json（音效表）、.mix.json（各軌響度、旁白與配樂差距、成品響度）。

--stage 只重做其中一段，其餘沿用已算好的音軌：
  voice＝重排旁白；bgm＝重做配樂（搭配 --reselect-bgm 換一組曲目，不必重新配音）；sfx＝重做音效與環境音；mix＝只用新的增益重新混音。
各段以內容雜湊快取，--stage all 時沒變的音軌不會重算（--force 強制重算）。
--gain 是各軌的 dB 微調；加 --save-gains 會存到 <src>/data/audio/<seq>.mixer.json，之後每次混音都套用。
--legacy 使用 v0.3 的合成配樂（mix_audio_legacy.py）；找不到素材庫時也會自動退回。

只用 Python 3.11 標準函式庫＋ffmpeg。
"""
from __future__ import annotations

import argparse
import array
import json
import math
import os
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import audio_library as L  # noqa: E402
import audio_mood  # noqa: E402
import audio_score  # noqa: E402
import audio_sfx  # noqa: E402

ROOT, PUBLIC, SR = L.ROOT, L.PUBLIC, L.SR
MIX = PUBLIC / "assets" / "audio" / "mix"
OUT = ROOT / "out" / "audio"
MIX_VERSION = "2"

VOICE_LUFS = -16.0
FINAL_LUFS = -16.0
TRUE_PEAK = -1.5
BGM_LEVEL_LUFS = -24.0   # BGM stem before ducking (what you hear in pauses, intro and outro)
BGM_DUCK_DB = -12.0      # extra reduction while narration speaks
AMB_DUCK_DB = -10.0
SFX_DUCK_DB = -3.0
DUCK_ATTACK = 0.25       # the duck is finished this long BEFORE the first word (look-ahead, not a compressor reacting late)
DUCK_HOLD = 0.10
DUCK_RELEASE = 0.60
DUCK_MERGE_GAP = 0.45    # pauses shorter than this do not move the music at all
STEMS = ("voice", "bgm", "sfx", "ambience")
STEM_ZH = {"voice": "旁白", "bgm": "配樂", "sfx": "音效", "ambience": "環境音"}
EP01_MOODS = {"act01": "mystery", "act02": "light", "act03": "light", "act04": "pulse", "act05": "pulse", "act06": "rise", "act07": "outro"}

sys.stdout.reconfigure(encoding="utf-8")


def say(msg: str) -> None:
    print(msg, flush=True)


# ---------------- ducking envelope ----------------

def merge_spans(spans: list[tuple[float, float]], gap: float) -> list[tuple[float, float]]:
    out: list[list[float]] = []
    for s, e in sorted(spans):
        if out and s - out[-1][1] < gap:
            out[-1][1] = max(out[-1][1], e)
        else:
            out.append([s, e])
    return [(a, b) for a, b in out]


def duck_envelope(spans: list[tuple[float, float]], total: float, depth_db: float, path: Path, attack: float = DUCK_ATTACK, release: float = DUCK_RELEASE) -> None:
    """說話區段 → 1 kHz 的增益曲線 WAV（滿刻度＝不壓）。前視：在第一個字之前就壓好；餘弦曲線，沒有折角。"""
    n = int(total * 1000) + 2
    w = [0.0] * n  # duck amount 0..1
    for s, e in merge_spans(spans, DUCK_MERGE_GAP):
        a0, a1 = s - 0.02 - attack, s - 0.02
        r0, r1 = e + DUCK_HOLD, e + DUCK_HOLD + release
        for i in range(max(0, int(a0 * 1000)), min(n, int(r1 * 1000) + 1)):
            t = i / 1000
            if t < a1:
                v = 0.5 - 0.5 * math.cos(math.pi * (t - a0) / attack)
            elif t <= r0:
                v = 1.0
            else:
                v = 0.5 + 0.5 * math.cos(math.pi * (t - r0) / release)
            if v > w[i]:
                w[i] = v
    pcm = array.array("h", bytes(n * 4))
    vals = array.array("h", [int(32767 * 10 ** (depth_db * v / 20)) for v in w])
    pcm[0::2] = vals
    pcm[1::2] = vals
    L.write_wav(path, pcm, ch=2, sr=1000)


def apply_envelope(src: Path, env: Path, dst: Path, gain_db: float, frames: int, eq: str = "") -> None:
    L.ff(["-i", str(src), "-i", str(env), "-filter_complex",
          f"[1:a]aresample={SR}[e];[0:a]volume={gain_db:.3f}dB{eq}[b];[b][e]amultiply,apad=whole_len={frames},atrim=end_sample={frames}[o]",
          "-map", "[o]", "-ar", str(SR), "-ac", "2", "-c:a", "pcm_s16le", str(dst)])


# ---------------- master ----------------

def master(premix: Path, final: Path, frames: int, target: float = FINAL_LUFS, tp_max: float = TRUE_PEAK) -> dict:
    """整體響度 → 4 倍超取樣前視限幅 → 量測；真峰值或響度不合格就調整後重做（最多 6 次）。"""
    i_in, tp_in = L.ebur128(premix)
    gain = target - i_in if i_in > -60 else 0.0
    ceiling = tp_max - 0.3
    hist = []
    i_out, tp_out = i_in, tp_in
    for _ in range(6):
        lim = 10 ** (ceiling / 20)
        L.ff(["-i", str(premix), "-af",
              f"volume={gain:.3f}dB,aresample={SR * 4},apad=pad_len=960,alimiter=limit={lim:.5f}:attack=5:release=60:level=disabled,"
              f"atrim=start_sample=959,asetpts=PTS-STARTPTS,aresample={SR},apad=whole_len={frames},atrim=end_sample={frames}",
              "-ar", str(SR), "-ac", "2", "-c:a", "pcm_s16le", str(final)])
        i_out, tp_out = L.ebur128(final)
        hist.append({"gainDb": round(gain, 2), "ceilingDb": round(ceiling, 2), "lufs": round(i_out, 2), "truePeak": round(tp_out, 2)})
        ok_tp, ok_i = tp_out <= tp_max, (abs(i_out - target) <= 0.3 or i_in <= -60)
        if ok_tp and ok_i:
            break
        if not ok_tp:
            ceiling -= (tp_out - tp_max) + 0.1
        if not ok_i:
            gain += (target - i_out)
    return {"inputLufs": round(i_in, 2), "inputTruePeak": round(tp_in, 2), "lufs": round(i_out, 2), "truePeak": round(tp_out, 2), "iterations": hist,
            "ok": bool(tp_out <= tp_max and abs(i_out - target) <= 0.5)}


def speech_delta(v_rows, b_rows, spans: list[tuple[float, float]]) -> dict:
    """說話區段內，旁白與另一軌的平均響度差（dB，以 400 ms momentary 能量平均）。"""
    def inside(t: float) -> bool:
        return any(s + 0.4 <= t <= e for s, e in spans)
    bm = {round(t, 1): m for t, m, _ in b_rows}
    ev = eb = 0.0
    n = 0
    for t, m, _ in v_rows:
        k = round(t, 1)
        if k in bm and m > -45 and inside(t):
            ev += 10 ** (m / 10)
            eb += 10 ** (bm[k] / 10)
            n += 1
    if not n or eb <= 0:
        return {"deltaDb": None, "windows": n}
    return {"deltaDb": round(10 * math.log10(ev / eb), 2), "voiceLufs": round(10 * math.log10(ev / n), 2), "otherLufs": round(10 * math.log10(eb / n), 2), "windows": n}


# ---------------- stages ----------------

class Mixer:
    def __init__(self, a):
        self.a = a
        self.seq = a.seq
        self.src = ROOT / a.src
        self.name = a.mix_name or a.seq
        self.tl_path = self.src / "data" / "timeline.generated.json"
        self.work = MIX / f"_{self.name}"
        self.stems = self.work / "stems"
        self.final = MIX / f"{self.name}.wav"
        self.cache_path = self.work / "cache.json"
        self.mixer_path = self.src / "data" / "audio" / f"{self.seq}.mixer.json"
        self.timing: dict[str, float] = {}
        self.redone: list[str] = []
        self.score = None

    # -- inputs
    def load(self) -> None:
        if not self.tl_path.exists():
            raise L.AudioError(f"找不到時間軸 {self.tl_path}，請先執行 build_timeline.py --seq {self.seq}")
        all_tl = json.loads(self.tl_path.read_text(encoding="utf-8"))
        if self.seq not in all_tl:
            raise L.AudioError(f"時間軸裡沒有 {self.seq}（現有：{'、'.join(all_tl) or '無'}）。請先執行 build_timeline.py --seq {self.seq}")
        self.tl = all_tl[self.seq]
        self.total = self.tl["totalFrames"] / self.tl["fps"]
        self.frames = int(round(self.total * SR))
        try:
            self.nar = json.loads((self.src / "data" / "narration.json").read_text(encoding="utf-8"))["sequences"].get(self.seq)
        except (OSError, KeyError, json.JSONDecodeError):
            self.nar = None
        if self.seq == "ep01" and self.nar and not any(s.get("mood") for s in self.nar.get("scenes", [])):
            self.nar = {**self.nar, "scenes": [{**s, "mood": EP01_MOODS.get(s["id"])} for s in self.nar["scenes"]]}
        pp = Path(self.a.plan) if self.a.plan else self.src / "data" / "audio" / f"{self.seq}.json"
        if self.a.plan and not pp.is_file():
            raise L.AudioError(f"找不到音訊規劃：{self.a.plan}")
        try:
            self.plan = json.loads(pp.read_text(encoding="utf-8")) if pp.is_file() else None
        except json.JSONDecodeError as e:
            raise L.AudioError(f"音訊規劃 {pp} 不是有效的 JSON：{e}")
        self.plan_path = pp if self.plan is not None else None
        self.lib = L.load_library()
        self.mixer = json.loads(self.mixer_path.read_text(encoding="utf-8")) if self.mixer_path.is_file() else {}
        self.gains = {k: float((self.mixer.get("gains") or {}).get(k, 0.0)) for k in STEMS}
        if self.a.gain:
            for part in self.a.gain.split(","):
                m = re.fullmatch(r"\s*(\w+)\s*=\s*([+-]?[\d.]+)\s*", part)
                if not m or m.group(1) not in STEMS:
                    raise L.AudioError(f"--gain 格式錯誤：「{part}」。範例：--gain voice=0,bgm=-2,sfx=+1,ambience=-3")
                self.gains[m.group(1)] = max(-40.0, min(12.0, float(m.group(2))))
        self.user_bgm = None
        if self.a.bgm:
            p = Path(self.a.bgm)
            p = p if p.is_absolute() else ROOT / p
            if not p.is_file():
                raise L.AudioError(f"找不到背景音樂檔：{self.a.bgm}")
            self.user_bgm = p
        self.stems.mkdir(parents=True, exist_ok=True)
        OUT.mkdir(parents=True, exist_ok=True)
        self.cache = json.loads(self.cache_path.read_text(encoding="utf-8")) if self.cache_path.is_file() else {}
        self.spans = audio_sfx.speech_spans(self.tl)

    def save_cache(self) -> None:
        self.cache_path.write_text(json.dumps(self.cache, ensure_ascii=False, indent=1), encoding="utf-8")

    def fresh(self, stage: str, key: str, files: list[Path]) -> bool:
        return (not self.a.force) and self.cache.get(stage) == key and all(f.is_file() for f in files)

    def timed(self, name: str, t0: float) -> None:
        self.timing[name] = round(self.timing.get(name, 0.0) + time.time() - t0, 2)

    # -- voice
    def voice_key(self) -> str:
        rows = []
        for ln in self.tl["lines"]:
            if ln.get("estimated"):
                continue
            p = PUBLIC / ln["audio"]
            st = p.stat() if p.is_file() else None
            rows.append((ln["id"], ln["start"], ln["audio"], st.st_size if st else -1, int(st.st_mtime) if st else -1))
        return L.sha_text(MIX_VERSION, rows, self.frames, VOICE_LUFS)

    def stage_voice(self, forced: bool) -> None:
        out = self.stems / "voice.wav"
        key = self.voice_key()
        if not forced and self.fresh("voice", key, [out]):
            say("   旁白軌：沿用（內容未變）")
            return
        t0 = time.time()
        lines = [x for x in self.tl["lines"] if not x.get("estimated")]
        if len(lines) < len(self.tl["lines"]):
            say(f"   ! 有 {len(self.tl['lines']) - len(lines)} 句尚無音檔（估算），本次混音不含這些句子")
        missing = [x["audio"] for x in lines if not (PUBLIC / x["audio"]).is_file()]
        if missing:
            raise L.AudioError(f"缺少旁白音檔 {missing[0]}" + (f" 等 {len(missing)} 個" if len(missing) > 1 else "") + "，請先產生配音")
        with ThreadPoolExecutor(max_workers=min(8, os.cpu_count() or 4)) as ex:
            pcms = list(ex.map(lambda x: L.decode(PUBLIC / x["audio"], ch=1), lines))
        buf = array.array("h", bytes(self.frames * 2))
        last_end = 0
        for ln, p in zip(lines, pcms):
            pos = int(round(ln["start"] * SR))
            n = min(len(p), self.frames - pos)
            if n <= 0:
                continue
            ov = max(0, min(n, last_end - pos))
            if ov:  # overlapping lines (rare): add
                seg = buf[pos:pos + ov]
                buf[pos:pos + ov] = array.array("h", [max(-32768, min(32767, x + y)) for x, y in zip(seg, p[:ov])])
            buf[pos + ov:pos + n] = p[ov:n]
            last_end = max(last_end, pos + n)
        raw = self.work / "voice_raw.wav"
        L.write_wav(raw, buf, ch=1)
        i_raw, _ = L.ebur128(raw)
        i_v = i_raw
        gain = VOICE_LUFS - i_raw if i_raw > -60 else 0.0
        for _ in range(3):  # a light peak limiter protects against the odd loud syllable; re-check the loudness it leaves
            L.ff(["-i", str(raw), "-af", f"volume={gain:.3f}dB,apad=pad_len=144,alimiter=limit=0.794:attack=3:release=40:level=disabled,atrim=start_sample=143,"
                  f"asetpts=PTS-STARTPTS,apad=whole_len={self.frames},atrim=end_sample={self.frames}", "-ar", str(SR), "-ac", "2", "-c:a", "pcm_s16le", str(out)])
            i_v, _ = L.ebur128(out)
            if abs(i_v - VOICE_LUFS) <= 0.15 or i_raw <= -60:
                break
            gain += VOICE_LUFS - i_v
        raw.unlink(missing_ok=True)
        self.cache["voice"] = key
        self.redone.append("voice")
        self.timed("voice", t0)
        say(f"   旁白軌：{len(lines)} 句 → {i_v:.1f} LUFS（{self.timing['voice']:.1f}s）")

    # -- bgm
    def selection(self) -> tuple[int, int]:
        sel = self.mixer.get("bgm") or {}
        seed = self.a.seed if self.a.seed is not None else int(sel.get("seed", audio_score.default_seed(self.seq)))
        it = int(sel.get("iteration", 0)) if (self.a.seed is None or self.a.seed == sel.get("seed")) else 0
        return seed, it

    def stage_bgm(self, forced: bool) -> None:
        raw, out, rp = self.work / "bgm_raw.wav", self.stems / "bgm.wav", OUT / f"{self.name}.score.json"
        seed, it = self.selection()
        if self.a.reselect_bgm and self.user_bgm is None:
            prev = [c.get("track") for c in json.loads(rp.read_text(encoding="utf-8")).get("cues", [])] if rp.is_file() else None
            moods = audio_mood.analyze(self.nar, self.tl, self.plan) if self.tl.get("scenes") else []
            cues = audio_score.build_cues(self.tl, moods)
            base = audio_score.select_tracks([dict(c) for c in cues], self.lib, seed, it) if prev is None else prev
            for k in range(1, 40):
                if audio_score.select_tracks([dict(c) for c in cues], self.lib, seed, it + k) != base:
                    it += k
                    break
            else:
                say("   ! 換一組配樂：素材庫裡沒有其他可行的組合（曲目太少或都被規劃指定了）")
        if self.a.reselect_bgm or self.a.seed is not None:
            self.mixer["bgm"] = {"seed": seed, "iteration": it}
            self.save_mixer()
        st = self.user_bgm.stat() if self.user_bgm else None
        skey = L.sha_text(audio_score.SCORE_VERSION, self.tl.get("scenes"), self.frames,
                          [(s.get("id"), s.get("mood"), [(l.get("subtitle"), l.get("speaker")) for l in s.get("lines", [])]) for s in (self.nar or {}).get("scenes", [])],
                          (self.plan or {}).get("bgm"), seed, it, L.library_hash(self.lib), (str(self.user_bgm), st.st_size, int(st.st_mtime)) if st else None,
                          os.environ.get("PIKARA_BGM_STRETCH"))
        if not forced and self.fresh("bgm_raw", skey, [raw, rp]):
            self.score = json.loads(rp.read_text(encoding="utf-8"))
            did = False
        else:
            t0 = time.time()
            self.score = audio_score.build_score(self.tl, self.nar, self.plan, self.lib, seed, it, self.user_bgm, raw)
            rp.write_text(json.dumps(self.score, ensure_ascii=False, indent=1), encoding="utf-8")
            self.cache["bgm_raw"] = skey
            self.timed("bgm_score", t0)
            did = True
        dkey = L.sha_text(skey, self.spans, BGM_LEVEL_LUFS, BGM_DUCK_DB, MIX_VERSION)
        if not did and not forced and self.fresh("bgm", dkey, [out]):
            say("   配樂軌：沿用（選曲與旁白時間未變）")
            return
        t0 = time.time()
        # underscore leveller: a slow, gentle compressor so a track's loud section does not climb over the narration,
        # then a small presence dip so the music leaves room for consonants even in the pauses
        i_raw, _ = L.ebur128(raw)
        lev = self.work / "bgm_level.wav"
        g0 = (-20.0 - i_raw) if i_raw > -60 else 0.0
        L.ff(["-i", str(raw), "-af", f"volume={g0:.3f}dB,acompressor=threshold=0.10:ratio=2.5:attack=60:release=900:knee=6:makeup=1,equalizer=f=2800:t=q:w=0.8:g=-2.5",
              "-ar", str(SR), "-ac", "2", "-c:a", "pcm_s16le", str(lev)])
        i_lev, _ = L.ebur128(lev)
        env = self.work / "duck_bgm.wav"
        duck_envelope(self.spans, self.total, BGM_DUCK_DB, env)
        apply_envelope(lev, env, out, BGM_LEVEL_LUFS - i_lev if i_lev > -60 else 0.0, self.frames)
        lev.unlink(missing_ok=True)
        self.cache["bgm"] = dkey
        self.redone.append("bgm")
        self.timed("bgm_duck", t0)
        s = self.score["stats"]
        say(f"   配樂軌：{s['cues']} 段、{s['distinctTracks']} 首、{s['distinctMoods']} 種情緒" + ("（已選曲）" if did else "")
            + f"（{self.timing.get('bgm_score', 0) + self.timing['bgm_duck']:.1f}s）")
        if did:
            for c in self.score["cues"]:
                if c.get("track"):
                    say(f"      {c['start']:6.1f}s  {L.MOOD_ZH.get(c['mood'], c['mood'])} → {c['track']}  {c.get('bpm'):g} BPM 微調 {c['maxStretchPct']:.1f}%  {c['bars']:g} 小節  收尾：{c['out']}")
                else:
                    say(f"      {c['start']:6.1f}s  （無配樂）")

    # -- sfx + ambience
    def builtin_plan(self) -> dict | None:
        """ep01 的手工音效表（沿用 v0.3 的設計，改用新素材庫）。"""
        if self.seq != "ep01" or self.plan is not None:
            return self.plan
        sc = {s["id"]: s for s in self.tl["scenes"]}
        at = lambda act, name: sc[act]["anchors"][name]["time"] if name in sc.get(act, {}).get("anchors", {}) else None  # noqa: E731
        ev: list[dict] = []
        o, ans = at("act01", "open"), at("act01", "answer")
        if o is not None and ans is not None:
            t0, t1 = o + (ans - o) * 4 / 114, o + (ans - o) * 104 / 114
            t, k = t0, 0
            while t < t1:
                ev.append({"time": t, "id": f"ui_click_{k % 3 + 1:02d}", "gain": -14.0 - (k % 3) * 2.0})
                t += 0.085 * (4.2 + ((k * 7) % 5) * 0.9)
                k += 1
            ev.append({"time": ans, "id": "signal_chirp_up_01", "gain": -15.0})
        e, off = at("act01", "enter"), at("act01", "offline")
        if e is not None and off is not None:
            ev.append({"time": e + (off - e) * 28 / 60, "id": "move_whoosh_slow_01", "gain": -15.0})
        m = at("act01", "multiply")
        if m is not None:
            ev.append({"time": m, "id": "compute_accent_04", "gain": -18.0})
        for i, s in enumerate(self.tl["scenes"][1:]):
            ev.append({"time": s["startFrame"] / self.tl["fps"], "id": audio_sfx.TRANSITIONS[i % len(audio_sfx.TRANSITIONS)], "gain": -18.0})
        for k, (act, name) in enumerate([("act02", "packet"), ("act02", "return"), ("act03", "notdb"), ("act04", "notdelete"), ("act04", "container"),
                                         ("act05", "offload"), ("act06", "sample"), ("act06", "append")]):
            t = at(act, name)
            if t is not None:
                ev.append({"time": t, "id": ["data_packet_01", "signal_blip_01", "ui_select_01", "signal_ping_01"][k % 4], "gain": -19.0})
        b = at("act07", "brand")
        if b is not None:
            ev.append({"time": b - 0.2, "id": "hit_brand_chime_01", "gain": -13.0})
        return {"sfx": ev}

    def stage_sfx(self, forced: bool) -> None:
        raw_s, raw_a = self.work / "sfx_raw.wav", self.work / "ambience_raw.wav"
        out_s, out_a, rp = self.stems / "sfx.wav", self.stems / "ambience.wav", OUT / f"{self.name}.cues.json"
        plan = self.builtin_plan()
        score = self.score
        if score is None:
            sp = OUT / f"{self.name}.score.json"
            score = json.loads(sp.read_text(encoding="utf-8")) if sp.is_file() else None
        key = L.sha_text(audio_sfx.SFX_VERSION, MIX_VERSION, {k: plan.get(k) for k in ("sfx", "ambience")} if plan else None, self.tl.get("scenes"),
                         [(l["id"], l["start"], l["end"]) for l in self.tl["lines"]], self.spans, L.library_hash(self.lib),
                         (score or {}).get("hits"), [(m["scene"], m["mood"]) for m in (score or {}).get("moods", [])], self.frames,
                         [(l.get("id"), l.get("speaker")) for s in (self.nar or {}).get("scenes", []) for l in s.get("lines", [])], SFX_DUCK_DB, AMB_DUCK_DB)
        if not forced and self.fresh("sfx", key, [out_s, out_a, rp]):
            say("   音效／環境音軌：沿用（規劃與時間軸未變）")
            return
        t0 = time.time()
        cues = audio_sfx.build(self.tl, self.nar, plan, self.lib, score, raw_s, raw_a)
        rp.write_text(json.dumps(cues, ensure_ascii=False, indent=1), encoding="utf-8")
        env_s, env_a = self.work / "duck_sfx.wav", self.work / "duck_amb.wav"
        duck_envelope(self.spans, self.total, SFX_DUCK_DB, env_s, attack=0.06, release=0.25)
        duck_envelope(self.spans, self.total, AMB_DUCK_DB, env_a)
        with ThreadPoolExecutor(max_workers=2) as ex:
            list(ex.map(lambda j: apply_envelope(*j), [(raw_s, env_s, out_s, 0.0, self.frames), (raw_a, env_a, out_a, 0.0, self.frames)]))
        self.cache["sfx"] = key
        self.redone += ["sfx", "ambience"]
        self.timed("sfx", t0)
        st = cues["stats"]
        say(f"   音效軌：{st['sfx']} 個（{st['distinctSfx']} 種，{'依音訊規劃' if cues['source'] == 'plan' else '自動規則'}；說話中 {st['underSpeech']} 個已降低），"
            f"環境音 {st['ambience']} 段（{self.timing['sfx']:.1f}s）")
        for w in cues.get("warnings", []):
            say(f"   ! {w}")

    # -- mix
    def save_mixer(self) -> None:
        self.mixer_path.parent.mkdir(parents=True, exist_ok=True)
        self.mixer_path.write_text(json.dumps(self.mixer, ensure_ascii=False, indent=1), encoding="utf-8")

    def stage_mix(self) -> dict:
        t0 = time.time()
        paths = {k: self.stems / f"{k}.wav" for k in STEMS}
        missing = [k for k, p in paths.items() if not p.is_file()]
        if missing:
            raise L.AudioError(f"缺少音軌：{'、'.join(STEM_ZH[k] for k in missing)}。請先以 --stage all 完整混音一次")
        pre = self.work / "premix.wav"
        args, fc = [], []
        for i, k in enumerate(STEMS):
            args += ["-i", str(paths[k])]
            fc.append(f"[{i}:a]volume={self.gains[k]:.3f}dB[g{i}]")
        L.ff([*args, "-filter_complex", ";".join(fc) + ";" + "".join(f"[g{i}]" for i in range(4)) + "amix=inputs=4:normalize=0:duration=first:dropout_transition=0[o]",
              "-map", "[o]", "-ar", str(SR), "-c:a", "pcm_f32le", str(pre)])
        m = master(pre, self.final, self.frames)
        pre.unlink(missing_ok=True)
        with ThreadPoolExecutor(max_workers=4) as ex:
            meas = dict(zip(STEMS, ex.map(lambda k: L.ebur128(paths[k], series=True), STEMS)))
        stems = {k: {"file": paths[k].relative_to(ROOT).as_posix(), "lufs": round(meas[k][0], 2), "truePeak": round(meas[k][1], 2), "gainDb": self.gains[k]} for k in STEMS}
        ducks = merge_spans(self.spans, DUCK_MERGE_GAP)
        vb = speech_delta(meas["voice"][2], meas["bgm"][2], ducks)
        vs = speech_delta(meas["voice"][2], meas["sfx"][2], ducks)
        for d, k in ((vb, "bgm"), (vs, "sfx")):
            if d.get("deltaDb") is not None:
                d["deltaDb"] = round(d["deltaDb"] + self.gains["voice"] - self.gains[k], 2)
        self.timed("mix", t0)
        pp = self.plan_path
        rep = {"version": 1, "seq": self.seq, "mixName": self.name, "duration": round(self.total, 3), "frames": self.frames, "sampleRate": SR,
               "master": {"file": self.final.relative_to(ROOT).as_posix(), "lufs": m["lufs"], "truePeak": m["truePeak"], "targetLufs": FINAL_LUFS, "truePeakMax": TRUE_PEAK,
                          "ok": m["ok"], "premixLufs": m["inputLufs"], "iterations": m["iterations"]},
               "stems": stems, "gains": self.gains,
               "voiceVsBgmDuringSpeech": vb, "voiceVsSfxDuringSpeech": vs,
               "ducking": {"bgmLevelLufs": BGM_LEVEL_LUFS, "bgmDuckDb": BGM_DUCK_DB, "ambienceDuckDb": AMB_DUCK_DB, "sfxDuckDb": SFX_DUCK_DB, "attack": DUCK_ATTACK,
                           "release": DUCK_RELEASE, "speechSpans": len(ducks), "pausesOver0_8s": sum(1 for a, b in zip(ducks, ducks[1:]) if b[0] - a[1] >= 0.8)},
               "plan": (pp.relative_to(ROOT).as_posix() if ROOT in pp.parents else str(pp)) if pp else None,
               "engine": "v0.4", "stagesRedone": self.redone, "timing": self.timing,
               "reports": {"score": f"out/audio/{self.name}.score.json", "cues": f"out/audio/{self.name}.cues.json"}}
        (OUT / f"{self.name}.mix.json").write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
        return rep

    def run(self) -> int:
        t_all = time.time()
        self.load()
        st = self.a.stage
        say(f"[{self.seq}] 混音開始：長度 {self.total:.1f}s，階段 {st}" + (f"，音訊規劃 {self.plan_path.name}" if self.plan_path else "，沒有音訊規劃（自動選曲與音效）"))
        if st in ("all", "voice") or not (self.stems / "voice.wav").is_file():
            self.stage_voice(forced=st == "voice")
        if st in ("all", "bgm") or self.a.reselect_bgm or not (self.stems / "bgm.wav").is_file():
            self.stage_bgm(forced=st == "bgm" and not self.a.reselect_bgm)
        if st in ("all", "sfx") or not (self.stems / "sfx.wav").is_file() or not (self.stems / "ambience.wav").is_file():
            self.stage_sfx(forced=st == "sfx")
        self.save_cache()
        if self.a.save_gains:
            self.mixer["gains"] = self.gains
            self.save_mixer()
            say(f"   已儲存各軌增益 → {self.mixer_path}")
        rep = self.stage_mix()
        m = rep["master"]
        say(f"[{self.seq}] 混音完成：{m['file']}（{time.time() - t_all:.1f}s）")
        say(f"   成品響度 {m['lufs']:.1f} LUFS（目標 {FINAL_LUFS:.0f}±0.5），真峰值 {m['truePeak']:.1f} dBTP（上限 {TRUE_PEAK}）{'' if m['ok'] else '  ← 未達標'}")
        vb = rep["voiceVsBgmDuringSpeech"]
        say("   各軌：" + "，".join(f"{STEM_ZH[k]} {rep['stems'][k]['lufs']:.1f} LUFS" + (f"（{self.gains[k]:+.1f} dB）" if self.gains[k] else "") for k in STEMS))
        if vb.get("deltaDb") is not None:
            say(f"   說話時旁白比配樂大 {vb['deltaDb']:.1f} dB" + ("" if vb["deltaDb"] >= 14 else "  ← 配樂偏大，建議 --gain bgm=-3"))
        # re-read before writing back: another stage may have updated the timeline while we were mixing
        cur = json.loads(self.tl_path.read_text(encoding="utf-8"))
        if self.seq in cur:
            cur[self.seq]["mix"] = self.final.relative_to(PUBLIC).as_posix()
            self.tl_path.write_text(json.dumps(cur, ensure_ascii=False, indent=2), encoding="utf-8")
        return 0 if m["ok"] else 1


def run_legacy(a, reason: str) -> int:
    """v0.3 的合成配樂流程（mix_audio_legacy.py），成品再過一次新的母帶處理，確保真峰值達標。"""
    say(f"[{a.seq}] 使用 v0.3 混音流程（{reason}）")
    cmd = [sys.executable, str(Path(__file__).with_name("mix_audio_legacy.py")), "--seq", a.seq, "--src", a.src]
    if a.mix_name:
        cmd += ["--mix-name", a.mix_name]
    if a.bgm:
        cmd += ["--bgm", a.bgm]
    r = subprocess.run(cmd, cwd=ROOT)
    if r.returncode != 0:
        return r.returncode
    final = MIX / f"{a.mix_name or a.seq}.wav"
    tmp = final.with_suffix(".premaster.wav")
    final.replace(tmp)
    m = master(tmp, final, L.wav_frames(tmp))
    tmp.unlink(missing_ok=True)
    say(f"   母帶：{m['lufs']:.1f} LUFS，真峰值 {m['truePeak']:.1f} dBTP")
    return 0 if m["ok"] else 1


def main() -> int:
    ap = argparse.ArgumentParser(description="四軌混音（旁白／配樂／音效／環境音）")
    ap.add_argument("--seq", default="arttest")
    ap.add_argument("--src", default="src")
    ap.add_argument("--mix-name", default=None)
    ap.add_argument("--bgm", default=None, help="使用者提供的背景音樂（WAV／MP3…）：估計 BPM、以小節循環、正確淡出；不指定則依情緒自動選曲")
    ap.add_argument("--stage", default="all", choices=["all", "voice", "bgm", "sfx", "mix"])
    ap.add_argument("--reselect-bgm", action="store_true", help="換一組配樂（不重新配音）")
    ap.add_argument("--seed", type=int, default=None)
    ap.add_argument("--gain", default=None, help="各軌 dB 微調，例：voice=0,bgm=-2,sfx=+1,ambience=-3")
    ap.add_argument("--save-gains", action="store_true")
    ap.add_argument("--plan", default=None, help="音訊規劃 JSON（預設 <src>/data/audio/<seq>.json）")
    ap.add_argument("--force", action="store_true", help="忽略快取，全部重算")
    ap.add_argument("--legacy", action="store_true", help="使用 v0.3 的合成配樂流程")
    a = ap.parse_args()
    try:
        if a.legacy:
            return run_legacy(a, "--legacy")
        probs = L.verify_problems()
        if probs:
            say(f"   ! 音訊素材庫不完整（{probs[0]}" + (f" 等 {len(probs)} 項" if len(probs) > 1 else "") + "）")
            if not L.load_library():
                return run_legacy(a, "找不到素材庫 public/assets/library/library.json")
        return Mixer(a).run()
    except L.AudioError as e:
        say(f"[錯誤] {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
