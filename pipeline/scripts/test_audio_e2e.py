"""音訊引擎端到端測試：py -3.11 scripts/test_audio_e2e.py
合成一段 40 秒的時間軸（假旁白＝調變過的噪音）→ mix_audio.py → qa_audio.py：響度／真峰值達標、QA 通過；
只重做單一階段會沿用其他音軌；再做三個反例（配樂被硬切、母帶削波、音效延遲）確認 QA 會判定失敗。"""
from __future__ import annotations

import array
import json
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import audio_library as L  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8")
ROOT = L.ROOT
SEQ, NAME = "t40", "_test_t40"
SRC = ROOT / "out" / "audiotest_e2e" / "src"
VOICE = L.PUBLIC / "assets" / "audio" / "_test_audio" / SEQ
MIXDIR = L.PUBLIC / "assets" / "audio" / "mix"
PY = sys.executable
passed = 0


def ok(name: str) -> None:
    global passed
    passed += 1
    print(f"  ✓ {name}", flush=True)


def run(script: str, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run([PY, str(ROOT / "scripts" / script), "--seq", SEQ, "--src", SRC.relative_to(ROOT).as_posix(), "--mix-name", NAME, *args],
                          capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=ROOT)


def qa() -> tuple[int, dict]:
    r = run("qa_audio.py")
    rep = json.loads((ROOT / "out" / "qa" / f"{NAME}.audio.json").read_text(encoding="utf-8"))
    return r.returncode, {c["id"]: c for c in rep["checks"]}


# ---------------- synthetic episode ----------------
shutil.rmtree(SRC.parent, ignore_errors=True)
shutil.rmtree(MIXDIR / f"_{NAME}", ignore_errors=True)
(SRC / "data" / "audio").mkdir(parents=True)
VOICE.mkdir(parents=True, exist_ok=True)
fps = 60
durs = [2.6, 3.0, 2.4, 3.2, 2.8, 2.5, 3.1, 2.7, 2.9, 2.6, 3.0]
scene_of = [0, 0, 0, 0, 1, 1, 1, 1, 2, 2, 2]
titles = ["為什麼會當機？", "晶片裡的資料傳輸", "最後總結"]
texts = ["電腦到底為什麼會當機", "這個問題其實有個秘密", "我們先看看奇怪的地方", "到底發生了什麼事呢", "電晶體負責所有的運算", "資料在晶片核心之間傳輸",
         "快取與記憶體處理指令", "訊號沿著電路不停前進", "最後我們來總結一下", "記住今天的三個重點", "我們下次再見掰掰"]
lines, cues, t = [], [], 0.5
nar_scenes = [{"id": f"s{k + 1:02d}", "title": titles[k], "lines": []} for k in range(3)]
for i, d in enumerate(durs):
    lid = f"l{i + 1:02d}"
    f = VOICE / f"{lid}.wav"
    # fake narration: band-limited noise with a syllable-like tremolo (no silence inside), 40 ms fades
    subprocess.run(["ffmpeg", "-hide_banner", "-v", "error", "-y", "-f", "lavfi", "-i", f"anoisesrc=d={d}:c=pink:a=0.5:r=48000:seed={i + 1}", "-af",
                    f"highpass=f=180,lowpass=f=3200,tremolo=f=4.5:d=0.6,afade=t=in:d=0.04,afade=t=out:st={d - 0.04}:d=0.04", "-ac", "1", str(f)], check=True)
    sid = f"s{scene_of[i] + 1:02d}"
    rel = f.relative_to(L.PUBLIC).as_posix()
    lines.append({"id": lid, "scene": sid, "subtitle": texts[i], "speak": texts[i], "audio": rel, "sourceAudio": rel, "tempo": 1.0, "start": round(t, 3), "duration": d,
                  "end": round(t + d, 3), "estimated": False})
    cues.append({"text": texts[i], "start": round(t, 3), "end": round(t + d, 3)})
    nar_scenes[scene_of[i]]["lines"].append({"id": lid, "subtitle": texts[i]})
    last = i + 1 == len(durs) or scene_of[i + 1] != scene_of[i]
    t = round(t + d + (0.8 if last else 0.4), 3)
total = round(t - 0.8 + 1.6, 1)
bounds = [0.0]
for k in (1, 2):
    first = next(l for l in lines if l["scene"] == f"s{k + 1:02d}")
    bounds.append(round(first["start"] - 0.4, 3))
bounds.append(total)
scenes = []
for k in range(3):
    sid = f"s{k + 1:02d}"
    mine = [l for l in lines if l["scene"] == sid]
    a = mine[1]["start"]  # an anchor at the start of the 2nd line; the pause before it lets the QA isolate the onset
    scenes.append({"id": sid, "title": titles[k], "startFrame": round(bounds[k] * fps), "endFrame": round(bounds[k + 1] * fps), "start": bounds[k], "end": bounds[k + 1],
                   "anchors": {f"key{k}": {"time": a - 0.2, "frame": round((a - 0.2) * fps), "line": mine[1]["id"], "word": "x"}}})
tl = {SEQ: {"id": SEQ, "fps": fps, "duration": total, "totalFrames": round(total * fps), "lines": lines, "cues": cues, "scenes": scenes,
            "anchors": {k: v for s in scenes for k, v in s["anchors"].items()}}}
(SRC / "data" / "timeline.generated.json").write_text(json.dumps(tl, ensure_ascii=False, indent=1), encoding="utf-8")
(SRC / "data" / "narration.json").write_text(json.dumps({"fps": fps, "defaults": {"pauseAfter": 0.4, "sceneGap": 0.8, "leadIn": 0.5, "tail": 1.6},
                                                         "sequences": {SEQ: {"title": "測試", "scenes": nar_scenes}}}, ensure_ascii=False, indent=1), encoding="utf-8")
plan = {"bgm": {"scenes": {"s02": {"mood": "tech_electronic", "intensity": 0.6}}, "hits": []},
        "sfx": [{"scene": "s01", "at": "key0", "id": "ui_pop_01", "gain": -10}, {"scene": "s02", "at": "key1", "id": "mech_click_01", "gain": -8},
                {"scene": "s02", "at": "start", "id": "move_whoosh_fast_01"}, {"scene": "s03", "at": "key2", "id": "signal_blip_01", "gain": -10},
                {"scene": "s03", "at": "end", "offset": -3.5, "id": "hit_brand_chime_01"}],
        "ambience": [{"scene": "s02", "id": "amb_inside_chip", "gain": -30}]}
(SRC / "data" / "audio" / f"{SEQ}.json").write_text(json.dumps(plan, ensure_ascii=False, indent=1), encoding="utf-8")
ok(f"合成測試集：{total}s、3 幕、{len(lines)} 句假旁白")

# ---------------- mix ----------------
r = run("mix_audio.py")
assert r.returncode == 0, r.stdout[-1500:] + r.stderr[-1500:]
final = MIXDIR / f"{NAME}.wav"
stems = {k: MIXDIR / f"_{NAME}" / "stems" / f"{k}.wav" for k in ("voice", "bgm", "sfx", "ambience")}
frames = int(round(total * L.SR))
assert final.is_file() and L.wav_frames(final) == frames
for k, p in stems.items():
    assert p.is_file() and L.wav_frames(p) == frames, k
i, tp = L.ebur128(final)
assert abs(i + 16.0) <= 0.5, i
assert tp <= -1.5, tp
mix = json.loads((ROOT / "out" / "audio" / f"{NAME}.mix.json").read_text(encoding="utf-8"))
score = json.loads((ROOT / "out" / "audio" / f"{NAME}.score.json").read_text(encoding="utf-8"))
cuesr = json.loads((ROOT / "out" / "audio" / f"{NAME}.cues.json").read_text(encoding="utf-8"))
assert mix["master"]["ok"] and abs(mix["master"]["lufs"] - i) < 0.11 and set(mix["stems"]) == set(stems)
assert mix["voiceVsBgmDuringSpeech"]["deltaDb"] >= 14, mix["voiceVsBgmDuringSpeech"]
assert abs(mix["stems"]["voice"]["lufs"] + 16) <= 0.5
tlr = json.loads((SRC / "data" / "timeline.generated.json").read_text(encoding="utf-8"))
assert tlr[SEQ]["mix"] == f"assets/audio/mix/{NAME}.wav"
ok(f"混音：{i:.1f} LUFS、真峰值 {tp:.1f} dBTP、四條音軌長度正確、timeline.mix 已寫回")

moods = [m["mood"] for m in score["moods"]]
assert moods[1] == "tech_electronic" and score["moods"][1]["source"] == "plan" and moods[2] == "outro_summary", moods
tracks = [c["track"] for c in score["cues"]]
assert all(a != b for a, b in zip(tracks, tracks[1:])) and score["stats"]["adjacentRepeats"] == 0
assert score["cues"][-1]["out"] == "end" and score["cues"][-1]["endTail"]["at"] <= total - 1.5
assert all(c["maxStretchPct"] <= 4.01 for c in score["cues"])
assert len(score["transitions"]) == len(score["cues"]) - 1 and all(abs(t_["downbeatAt"] - t_["time"]) < 1e-6 for t_ in score["transitions"])
assert cuesr["source"] == "plan" and cuesr["stats"]["sfx"] == 5 and cuesr["stats"]["ambience"] == 1
ok(f"配樂：{' → '.join(tracks)}；片尾用寫好的結尾收掉；換曲點的重拍落在換幕時間")

code, ch = qa()
bad = {k: (v["status"], v["detail"]) for k, v in ch.items() if v["status"] == "fail"}
assert code == 0 and not bad, bad
assert ch["sfx_sync"]["status"] == "pass" and ch["sfx_sync"]["measured"] >= 3 and ch["sfx_sync"]["maxErrorMs"] <= 8, ch["sfx_sync"]
assert ch["loudness"]["status"] == "pass" and ch["music_cut"]["status"] == "pass" and ch["license"]["status"] == "pass", {k: v["status"] for k, v in ch.items()}
assert ch["bgm_level"]["status"] in ("pass", "warn") and ch["subtitle"]["status"] == "pass" and ch["voice"]["status"] == "pass", {k: (v["status"], v["detail"]) for k, v in ch.items()}
ok("QA 通過：" + "、".join(f"{k}={v['status']}" for k, v in ch.items()))

# ---------------- stages / cache ----------------
r = run("mix_audio.py")
assert r.returncode == 0 and r.stdout.count("沿用") == 3, r.stdout
r = run("mix_audio.py", "--stage", "bgm", "--reselect-bgm")
assert r.returncode == 0 and "旁白軌" not in r.stdout, r.stdout
score2 = json.loads((ROOT / "out" / "audio" / f"{NAME}.score.json").read_text(encoding="utf-8"))
assert [c["track"] for c in score2["cues"]] != tracks and score2["iteration"] > score["iteration"]
r = run("mix_audio.py", "--stage", "mix", "--gain", "bgm=-6,sfx=+2", "--save-gains")
mix2 = json.loads((ROOT / "out" / "audio" / f"{NAME}.mix.json").read_text(encoding="utf-8"))
assert r.returncode == 0 and mix2["gains"]["bgm"] == -6 and mix2["stagesRedone"] == [] and abs(mix2["master"]["lufs"] + 16) <= 0.5 and mix2["master"]["truePeak"] <= -1.5
assert mix2["voiceVsBgmDuringSpeech"]["deltaDb"] > mix["voiceVsBgmDuringSpeech"]["deltaDb"] + 3
saved = json.loads((SRC / "data" / "audio" / f"{SEQ}.mixer.json").read_text(encoding="utf-8"))
assert saved["gains"]["bgm"] == -6 and saved["bgm"]["iteration"] == score2["iteration"]
r = run("mix_audio.py", "--gain", "nope=1")
assert r.returncode == 1 and "[錯誤]" in r.stdout
ok("單一階段：快取沿用、--reselect-bgm 換曲不重排旁白、--stage mix 只重混、--save-gains 存檔、錯誤訊息")

# user BGM: loops on bars, fades at the end
ub = SRC.parent / "user_bgm.wav"
b = 60 / 100
subprocess.run(["ffmpeg", "-hide_banner", "-v", "error", "-y", "-f", "lavfi", "-i",
                f"aevalsrc='0.4*exp(-mod(t,{b})*14)*sin(2*PI*80*t)+0.1*sin(2*PI*220*t)+0.1*sin(2*PI*277*t)':s=48000:d=14", "-ac", "2", str(ub)], check=True)
r = run("mix_audio.py", "--bgm", str(ub), "--gain", "bgm=0,sfx=0")
assert r.returncode == 0, r.stdout[-800:]
s3 = json.loads((ROOT / "out" / "audio" / f"{NAME}.score.json").read_text(encoding="utf-8"))
assert s3["cues"][0]["user"] and abs(s3["cues"][0]["bpm"] - 100) < 1.5 and s3["cues"][0]["out"] == "fade", s3["cues"][0]
code, ch = qa()
assert ch["music_cut"]["status"] == "pass" and ch["loudness"]["status"] == "pass" and ch["license"]["status"] == "warn", {k: (v["status"], v["detail"]) for k, v in ch.items()}
ok(f"使用者配樂（--bgm）：估計 {s3['cues'][0]['bpm']} BPM、以小節循環、片尾淡出不硬切；QA 提醒沒有授權紀錄")

# back to the library score for the negative tests
(SRC / "data" / "audio" / f"{SEQ}.mixer.json").unlink()
r = run("mix_audio.py")
assert r.returncode == 0
code, ch = qa()
assert code == 0

# ---------------- negative tests ----------------
bak = SRC.parent / "bak"
bak.mkdir(exist_ok=True)


def tamper(path: Path, fn) -> None:
    shutil.copyfile(path, bak / path.name)
    pcm, chn, sr = L.read_wav(path)
    L.write_wav(path, fn(pcm), ch=chn, sr=sr)


def restore(path: Path) -> None:
    shutil.copyfile(bak / path.name, path)


def hard_cut(pcm):
    k = int(21.3 * L.SR) * 2          # music simply stops in the middle of a cue
    return pcm[:k] + array.array("h", bytes((len(pcm) - k) * 2))


tamper(stems["bgm"], hard_cut)
code, ch = qa()
assert code == 1 and ch["music_cut"]["status"] == "fail", ch["music_cut"]
restore(stems["bgm"])
ok("反例 1：配樂被硬切 → music_cut 失敗（" + ch["music_cut"]["detail"][:60] + "…）")


def cut_end(pcm):
    k = int((total - 2.5) * L.SR) * 2
    seg = array.array("h", [12000 if (j // 96) % 2 else -12000 for j in range(len(pcm) - k)])   # still loud at the very last sample
    return pcm[:k] + seg


tamper(stems["bgm"], cut_end)
code, ch = qa()
assert code == 1 and ch["music_cut"]["status"] == "fail" and "片尾" in ch["music_cut"]["detail"], ch["music_cut"]
restore(stems["bgm"])
ok("反例 2：片尾沒有收掉（最後一格仍有聲音）→ music_cut 失敗")

def dc_step(pcm):
    t0 = json.loads((ROOT / "out" / "audio" / f"{NAME}.score.json").read_text(encoding="utf-8"))["transitions"][0]["time"]
    k = int(t0 * L.SR) * 2
    return pcm[:k] + array.array("h", [9000] * 1920) + pcm[k + 1920:]


tamper(stems["bgm"], dc_step)
code, ch = qa()
assert code == 1 and ch["music_cut"]["status"] == "fail" and ch["music_cut"]["clicks"] >= 1, ch["music_cut"]
restore(stems["bgm"])
ok("反例 2b：換曲點有不連續的樣本（爆音）→ music_cut 失敗")

tamper(final, lambda pcm: array.array("h", [max(-32768, min(32767, v * 6)) for v in pcm]))
code, ch = qa()
assert code == 1 and ch["loudness"]["status"] == "fail" and ch["loudness"]["clippedRuns"] > 0, ch["loudness"]
restore(final)
ok(f"反例 3：母帶削波 → loudness 失敗（{ch['loudness']['clippedSamples']} 個削波樣本）")

tamper(stems["sfx"], lambda pcm: array.array("h", bytes(int(0.08 * L.SR) * 4)) + pcm[: len(pcm) - int(0.08 * L.SR) * 2])
code, ch = qa()
assert code == 1 and ch["sfx_sync"]["status"] == "fail" and 70 <= ch["sfx_sync"]["maxErrorMs"] <= 90, ch["sfx_sync"]
restore(stems["sfx"])
ok(f"反例 4：音效晚 80 ms → sfx_sync 失敗（量到 {ch['sfx_sync']['maxErrorMs']} ms）")

tamper(stems["bgm"], lambda pcm: array.array("h", [max(-32768, min(32767, v * 8)) for v in pcm]))
code, ch = qa()
assert code == 1 and ch["bgm_level"]["status"] == "fail", ch["bgm_level"]
restore(stems["bgm"])
ok("反例 5：配樂加大 18 dB → bgm_level 失敗")

cj = ROOT / "out" / "audio" / f"{NAME}.cues.json"
orig = cj.read_text(encoding="utf-8")
d = json.loads(orig)
d["cues"].append({"kind": "sfx", "id": "stolen_sound", "time": 1.0, "category": "ui"})
cj.write_text(json.dumps(d), encoding="utf-8")
code, ch = qa()
assert code == 1 and ch["license"]["status"] == "fail", ch["license"]
cj.write_text(orig, encoding="utf-8")
ok("反例 6：用到素材庫以外、沒有授權紀錄的素材 → license 失敗")

code, ch = qa()
assert code == 0, {k: v["status"] for k, v in ch.items()}
ok("還原後 QA 再次通過")

# ---------------- library import / verify ----------------
env_dir = SRC.parent / "lib"
shutil.rmtree(env_dir, ignore_errors=True)
env_dir.mkdir()
shutil.copyfile(L.LIB_DIR / "library.json", env_dir / "library.json")
import os  # noqa: E402
e = {**os.environ, "PIKARA_AUDIO_LIBRARY": str(env_dir), "PYTHONIOENCODING": "utf-8"}


def lib_cmd(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([PY, str(ROOT / "scripts" / "audio_library.py"), *args], capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=ROOT, env=e)


r = lib_cmd("import", str(ub), "--mood", "calm_science")
assert r.returncode == 1 and "授權" in r.stdout, r.stdout                      # refused without a license
proof = SRC.parent / "license.txt"
proof.write_text("I made this.", encoding="utf-8")
r = lib_cmd("import", str(ub), "--mood", "calm_science,tech_electronic", "--license-type", "own", "--author", "Tester", "--source-url", "https://example.invalid/x",
            "--proof", str(proof), "--title", "測試曲")
assert r.returncode == 0, r.stdout + r.stderr
um = json.loads((env_dir / "library.user.json").read_text(encoding="utf-8"))["items"][0]
assert um["id"].startswith("user_") and um["license"]["type"] == "own" and (env_dir / um["file"]).is_file() and (env_dir / um["license"]["proof"]).is_file()
assert abs(um["bpm"] - 100) < 1.5 and um["mood"] == ["calm_science", "tech_electronic"]
r = lib_cmd("list", "--kind", "music", "--mood", "calm_science", "--json")
assert um["id"] in [i["id"] for i in json.loads(r.stdout)["items"]]
assert lib_cmd("verify").returncode == 1                                        # the copied manifest has no audio files → verify must fail
assert lib_cmd("licenses", "--md", str(SRC.parent / "LIC.md")).returncode == 0 and "測試曲" in (SRC.parent / "LIC.md").read_text(encoding="utf-8")
r = lib_cmd("remove", um["id"])
assert r.returncode == 0 and not (env_dir / um["file"]).exists() and not json.loads((env_dir / "library.user.json").read_text(encoding="utf-8"))["items"]
assert lib_cmd("remove", "tech_electronic_01").returncode == 1
ok("素材庫：沒有授權拒絕匯入、匯入後有授權與證明檔、BPM 分析、list／licenses／remove、verify 缺檔會失敗")

print(f"全部通過（{passed} 項）")
