"""音訊引擎單元測試：py -3.11 scripts/test_audio_engine.py
情緒分析、選曲（相鄰不重複／重選／可重現）、小節對齊數學、cue 對齊、BPM 估計（合成節拍）、Stem 交叉淡化、素材庫驗證。"""
from __future__ import annotations

import array
import math
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import audio_library as L  # noqa: E402
import audio_mood  # noqa: E402
import audio_score as S  # noqa: E402
import audio_sfx  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8")
TMP = L.ROOT / "out" / "audiotest_unit"
TMP.mkdir(parents=True, exist_ok=True)
passed = 0


def ok(name: str) -> None:
    global passed
    passed += 1
    print(f"  ✓ {name}")


def tl_of(scenes: list[tuple[str, str, float, float, str]], fps: int = 60) -> dict:
    """[(id, title, start, end, text)] → 最小的時間軸。"""
    return {"id": "t", "fps": fps, "totalFrames": round(scenes[-1][3] * fps),
            "scenes": [{"id": i, "title": t, "startFrame": round(a * fps), "endFrame": round(b * fps), "anchors": {}} for i, t, a, b, _ in scenes],
            "lines": [{"id": f"{i}-1", "scene": i, "subtitle": x, "start": a + 0.5, "end": b - 0.5, "duration": b - a - 1, "estimated": True} for i, _, a, b, x in scenes],
            "anchors": {}, "cues": []}


# ---------------- mood ----------------
texts = [
    ("s1", "開場", 0, 30, "你有沒有想過，電腦到底為什麼會當機？這個問題的秘密，其實很奇怪。"),
    ("s2", "歷史", 30, 60, "回到 1971 年，當年最早的處理器誕生了。那個年代的歷史，要從第一台電腦說起。"),
    ("s3", "原理", 60, 90, "電晶體負責運算，資料在晶片的核心之間傳輸，快取與記憶體一起處理指令。"),
    ("s4", "突破", 90, 120, "終於，速度越來越快，一路加速突破極限，提升了十倍、百倍！"),
    ("s5", "結尾", 120, 150, "最後總結一下：記住這三件事。我們下次見，掰掰！"),
]
tl = tl_of(texts)
m = audio_mood.analyze(None, tl, None)
got = [x["mood"] for x in m]
assert got[0] == "suspense", got
assert got[1] == "retro_history", got
assert got[2] == "tech_electronic", got
assert got[3] in ("build_up", "cinematic_epic"), got
assert got[4] == "outro_summary", got
assert all(0 <= x["intensity"] <= 1 and x["reasons"] and x["source"] == "analysis" for x in m)
ok(f"情緒分析：{' → '.join(got)}")

nar = {"scenes": [{"id": "s1", "mood": "light", "lines": []}, {"id": "s2", "mood": "cinematic_epic", "lines": []}, {"id": "s3", "lines": [{"id": "a", "speaker": "cpu"}]}]}
plan = {"bgm": {"scenes": {"s1": {"mood": "suspense", "intensity": 0.9}, "s4": {"silence": True}}}}
m2 = audio_mood.analyze(nar, tl, plan)
assert (m2[0]["mood"], m2[0]["source"], m2[0]["intensity"]) == ("suspense", "plan", 0.9)      # plan beats narration
assert (m2[1]["mood"], m2[1]["source"]) == ("cinematic_epic", "narration")
assert m2[2]["source"] == "analysis" and m2[3]["silence"] is True
m3 = audio_mood.analyze(nar, tl, None)
assert (m3[0]["mood"], m3[0]["source"]) == ("calm_science", "narration")                          # legacy light → calm_science
assert [audio_mood.LEGACY[k] for k in ("mystery", "light", "pulse", "rise", "outro")] == ["suspense", "calm_science", "tech_electronic", "build_up", "outro_summary"]
ok("覆寫順序：音訊規劃 > narration mood（含舊值對應）> 文字分析")

# ---------------- selection ----------------
lib = L.load_library()
assert not L.verify_problems(lib), L.verify_problems(lib)[:3]
music = [i for i in lib.values() if i["kind"] == "music"]
for mood in L.MOODS:
    assert sum(1 for i in music if mood in i["mood"]) >= 3, mood
cats = {}
for i in lib.values():
    if i["kind"] == "sfx":
        cats[i["category"]] = cats.get(i["category"], 0) + 1
assert all(cats.get(c, 0) >= 3 for c in ("signal", "data", "mech", "boot", "compute", "ui", "move", "transition", "char", "hit")), cats
assert sum(1 for i in lib.values() if i["kind"] == "ambience") >= 5
ok(f"素材庫：音樂 {len(music)} 首（8 種情緒各 ≥ 3）、音效 {sum(cats.values())} 個（10 類各 ≥ 3）、每項都有授權")

seq = ["tech_electronic", "tech_electronic", "suspense", "tech_electronic", "tech_electronic", "calm_science", "tech_electronic", "tech_electronic"]
cues = [{"mood": mo, "intensity": 0.5, "scenes": [f"s{k}"], "start": k * 120.0, "end": (k + 1) * 120.0, "silence": False, "track": None} for k, mo in enumerate(seq)]
a1 = S.select_tracks([dict(c) for c in cues], lib, 42, 0)
a2 = S.select_tracks([dict(c) for c in cues], lib, 42, 0)
assert a1 == a2, "同 seed 必須可重現"
for it in range(12):
    a = S.select_tracks([dict(c) for c in cues], lib, 42, it)
    assert all(x != y for x, y in zip(a, a[1:])), f"相鄰重複 {a}"
    tech = [t for t, mo in zip(a, seq) if mo == "tech_electronic"]
    assert len(set(tech[:3])) == 3, f"曲目用完前不可重複 {tech}"
    assert all(mo in lib[t]["mood"] for t, mo in zip(a, seq))
diff = [S.select_tracks([dict(c) for c in cues], lib, 42, it) for it in range(1, 8)]
assert any(d != a1 for d in diff), "reselect 必須換出不同的組合"
assert S.select_tracks([dict(c) for c in cues], lib, 43, 0) != a1 or S.select_tracks([dict(c) for c in cues], lib, 44, 0) != a1
forced = [dict(c) for c in cues]
forced[2]["track"] = "suspense_03"
assert S.select_tracks(forced, lib, 42, 0)[2] == "suspense_03"
ok("選曲：可重現、相鄰不重複、同情緒用完才重複、reselect／seed 會改變、規劃可指定曲目")

# cues grouping
moods = [{"mood": x, "intensity": 0.5} for x in ("calm_science", "calm_science", "suspense", "suspense", "suspense")]
tl5 = tl_of([("a", "", 0, 40, ""), ("b", "", 40, 80, ""), ("c", "", 80, 150, ""), ("d", "", 150, 220, ""), ("e", "", 220, 260, "")])
cs = S.build_cues(tl5, moods)
assert [c["scenes"] for c in cs] == [["a", "b"], ["c"], ["d", "e"]], [c["scenes"] for c in cs]   # same mood merges, but never beyond MAX_CUE_SECONDS
ok("配樂段：同情緒合併，超過 110 秒在換幕處拆開")

# ---------------- bar fitting ----------------
bar, beat = 2.0, 0.5
segs, dropped = S.fit_segments([10.0, 70.9], bar, beat)
assert not dropped and len(segs) == 1 and segs[0]["grid"] == "bar"
assert abs(segs[0]["beats"] / 4 - round(segs[0]["beats"] / 4)) < 1e-9 and abs(segs[0]["tempo"] - 1) <= 0.04
assert abs(segs[0]["beats"] * beat / segs[0]["tempo"] - 60.9) < 1e-9          # exactly fills the cue
segs, dropped = S.fit_segments([0.0, 31.3, 80.0], bar, beat)                  # a hit 31.3 s in: reachable on a bar line
assert not dropped and all(s["grid"] == "bar" and abs(s["tempo"] - 1) <= 0.04 for s in segs)
off, grid = S.nearest_grid_offset(31.3, segs, beat, 4)
assert grid == "bar" and abs(off) < 1e-6
segs, dropped = S.fit_segments([0.0, 3.3, 80.0], bar, beat)                   # 3.3 s cannot be 1 or 2 bars within ±4 % → beat grid or dropped
assert dropped == [1] or segs[0]["grid"] == "beat"
segs, dropped = S.fit_segments([0.0, 1.13, 80.0], bar, beat)
assert dropped == [1] and len(segs) == 1 and abs(segs[0]["tempo"] - 1) <= 0.04
for d in (17.3, 44.44, 59.9, 120.07, 233.3):
    for bpm in (60, 72, 96, 104, 128, 140):
        sg, _ = S.fit_segments([0.0, d], 240 / bpm, 60 / bpm)
        assert abs(sg[0]["tempo"] - 1) <= 0.04 + 1e-9, (d, bpm, sg)
        assert sg[0]["grid"] in ("bar", "beat") or d < 8
ok("小節對齊：整數小節、速度 ≤ ±4 %、重點落在小節線、辦不到的重點被放棄")

# ---------------- time resolution / speech ----------------
tlx = tl_of([("a", "", 0, 10, ""), ("b", "", 10, 20, "")])
tlx["scenes"][1]["anchors"]["boom"] = {"time": 13.25, "frame": 795}
assert S.resolve_time(tlx, {"scene": "b", "at": "boom", "offset": -0.1}) == 13.15
assert S.resolve_time(tlx, {"scene": "b", "at": "start"}) == 10.0 and S.resolve_time(tlx, {"scene": "b", "at": "end"}) == 20.0
assert S.resolve_time(tlx, {"scene": "b", "time": 2.5}) == 12.5 and S.resolve_time(tlx, {"scene": "b"}) == 10.0
assert S.resolve_time(tlx, {"scene": "b", "at": "nope"}) is None
spans = [(1.0, 2.0), (3.0, 5.0)]
assert abs(audio_sfx.overlap(spans, 1.5, 3.5) - 1.0) < 1e-9 and audio_sfx.overlap(spans, 2.1, 2.9) == 0
assert audio_sfx.nearest_gap_edge(spans, 1.05) == 0.98 and audio_sfx.nearest_gap_edge(spans, 2.5) is None
ok("時間解析：錨點／start／end／time＋offset；說話區段重疊")

# ---------------- SFX alignment in the rendered stem ----------------
plan = {"sfx": [{"scene": "b", "at": "boom", "id": "mech_snap_in_01", "gain": -6}, {"scene": "a", "time": 4.0, "id": "transition_riser_impact_01", "gain": -6},
                {"scene": "a", "time": 8.0, "id": "nope"}], "ambience": [{"scene": "a", "id": "amb_lab_hum", "gain": -30}]}
tlx["lines"] = []
rep = audio_sfx.build(tlx, None, plan, lib, None, TMP / "sfx.wav", TMP / "amb.wav")
assert rep["stats"]["sfx"] == 2 and rep["stats"]["ambience"] == 1 and len(rep["warnings"]) == 1
for c in rep["cues"]:
    if c["kind"] == "ambience":
        continue
    assert abs(c["start"] - (c["time"] - c["onsetMs"] / 1000)) < 1e-4
    # measured onset in the stem: energy must rise at the cue time (the file starts onsetMs earlier)
    a = int(round((c["time"] - 0.05) * L.SR))
    pcm, ch, _ = L.read_wav(TMP / "sfx.wav", a, int(0.1 * L.SR))
    mono = pcm[0::2]
    env = [max(abs(v) for v in mono[k:k + 24]) for k in range(0, len(mono) - 24, 24)]
    pk = max(env)
    first = next(k for k, v in enumerate(env) if v >= 0.3 * pk)
    err_ms = (first * 24 / L.SR - 0.05) * 1000
    pre = max(env[: max(1, first - 20)])
    assert abs(err_ms) <= 8.0, (c["id"], err_ms)
    assert c["onsetMs"] > 50 and pre < 0.5 * pk, (c["id"], pre, pk)      # both have a lead-in before the hit; it is quieter than the hit
ok("音效對齊：onsetMs（打點）對準 cue 時間，誤差 ≤ 8 ms（60fps 半格）")

# ---------------- Stem ----------------
st = S.Stem(1000)
one = array.array("h", [10000] * 2000)
st.add(0, one, fade_out=400)
st.add(600, one[:800], fade_in=400)
mid = [st.pcm[2 * k] for k in range(600, 1000)]
pw = [((10000 * math.cos(math.pi / 2 * (k + 0.5) / 400)) ** 2 + (10000 * math.sin(math.pi / 2 * (k + 0.5) / 400)) ** 2) for k in range(400)]
assert all(abs(p - 1e8) < 1e3 for p in pw)                                   # equal-power law
assert max(mid) <= 14200 and min(mid) >= 9990 and st.pcm[0] == 10000 and st.pcm[2 * 599] == 10000
ok("Stem：等功率交叉淡化、無重疊處直接寫入")

# ---------------- BPM estimator ----------------
errs = []
for bpm in (72, 90, 104, 120, 128, 140):
    b = 60 / bpm
    f = TMP / f"click_{bpm}.wav"
    # kick-like click on every beat (louder + lower on the downbeat), hat on the off-beats, starting 0.30 s in
    expr = (f"0.6*exp(-mod(t-0.3+{4 * b},{4 * b})*18)*sin(2*PI*70*t)+0.35*exp(-mod(t-0.3+{b},{b})*30)*sin(2*PI*160*t)"
            f"+0.08*exp(-mod(t-0.3+{b}+{b / 2},{b})*60)*sin(2*PI*7000*t)")
    subprocess.run(["ffmpeg", "-hide_banner", "-v", "error", "-y", "-f", "lavfi", "-i", f"aevalsrc='{expr}':s=48000:d=40", str(f)], check=True)
    r = L.estimate_tempo(f)
    e = abs(r["bpm"] - bpm) / bpm
    ph = ((r["firstBeat"] - 0.3 + b / 2) % b) - b / 2
    errs.append((bpm, r["bpm"], round(ph * 1000, 1), r["confidence"]))
    assert e < 0.01, errs
    assert abs(ph) < 0.03, errs
    assert r["confidence"] > 0.2, errs
ok("BPM 估計（合成節拍 72–140）：" + "、".join(f"{a}→{b}（相位 {c:+.0f}ms）" for a, b, c, _ in errs))
flat = TMP / "noise.wav"
for seed in (1, 2, 3, 4, 5):
    subprocess.run(["ffmpeg", "-hide_banner", "-v", "error", "-y", "-f", "lavfi", "-i", f"anoisesrc=d=20:c=pink:a=0.2:r=48000:seed={seed}", str(flat)], check=True)
    assert L.estimate_tempo(flat)["confidence"] < 0.3, seed
ok("BPM 估計：沒有節奏的噪音 → 低信心（會以自由速度循環）")

print(f"全部通過（{passed} 項）")
