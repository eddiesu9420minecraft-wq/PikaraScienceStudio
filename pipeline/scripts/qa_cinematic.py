"""
v0.4.0 擴充品質檢查（彙整）：py -3.11 scripts/qa_cinematic.py <影片.mp4> --seq ep18 [--src src] [--mix-name ep18] [--report-tag EP18-30fps-1080p-gpu]

「程式沒有報錯」不是成功標準：這裡實際分析成片的畫面與聲音，並彙整模型、音訊、導演規劃、渲染報告的檢查結果。

  blank       空白／單色畫面（不只是全黑）：畫面亮度標準差過低超過 0.4 秒（場景交界的轉場除外）
  stutter     動畫卡頓：運動中突然出現的重複幀（前後都在動，中間一幀完全沒變）
  camera      攝影機異常：場景內、非鏡頭切換點的整幅畫面突跳
  sync        音畫同步：成片音軌與後製混音檔的時間差（應小於一幀）
  models      3D 模型：穿模、材質遺失、比例異常、授權（scripts/model_qa.py 的結果）
  audio       聲音：BGM 過大、音效不同步、削波、音樂截斷、配音停頓、字幕同步（scripts/qa_audio.py 的結果）
  licenses    外部素材授權：這部片用到的模型與音樂／音效都有授權紀錄
  gpu         GPU 記憶體：渲染時是否發生記憶體不足／context 遺失、VRAM 峰值是否貼近上限
  director    導演規劃：規劃檔有效、動畫確實使用規劃的 3D 引擎與模型、3D 畫面比例
  determinism 3D 逐幀確定性（scripts/verify_engine3d.mjs 的結果，若有）

輸出：out/qa/<影片名>.cinematic.json、.cinematic.md；有任何 fail 以代碼 1 結束。
"""
from __future__ import annotations

import argparse
import json
import math
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.stdout.reconfigure(encoding="utf-8")
PY = sys.executable


def sh(args: list[str], binary: bool = False, timeout: int = 1800):
    return subprocess.run(args, capture_output=True, cwd=ROOT, timeout=timeout) if binary else \
        subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=ROOT, timeout=timeout)


def load(p: Path):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def chk(cid: str, title: str, status: str, detail: str, items: list | None = None, **extra) -> dict:
    return {"id": cid, "title": title, "status": status, "detail": detail, "items": items or [], **extra}


def fmt_t(t: float) -> str:
    return f"{int(t // 60)}:{t % 60:05.2f}"


# ---------------------------------------------------------------- 畫面分析

def frame_stats(video: Path, fps: float) -> tuple[list[float], list[float]]:
    """每一幀：與上一幀的平均絕對差（0–255）、亮度標準差。用 ffmpeg 在 160×90 灰階上計算。"""
    w, h = 160, 90
    r = sh(["ffmpeg", "-hide_banner", "-v", "error", "-i", str(video), "-an", "-vf", f"scale={w}:{h}:flags=area,format=gray", "-f", "rawvideo", "-"], binary=True)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.decode("utf-8", "replace")[-400:])
    buf = r.stdout
    n = len(buf) // (w * h)
    diffs, stds = [0.0], []
    prev = None
    size = w * h
    for i in range(n):
        fr = buf[i * size:(i + 1) * size]
        # 取樣 1/4 的像素（每 4 個取 1 個）：速度與精度的折衷
        s = fr[::4]
        m = sum(s) / len(s)
        stds.append(math.sqrt(sum((x - m) * (x - m) for x in s[::3]) / len(s[::3])))
        if prev is not None:
            diffs.append(sum(abs(a - b) for a, b in zip(s, prev)) / len(s))
        prev = s
    return diffs, stds


def scene_bounds(tl: dict, speed: float) -> list[float]:
    return [float(s.get("start", s["startFrame"] / tl["fps"])) / speed for s in tl.get("scenes", [])]


def planned_cuts(seq: str, src: str, tl: dict, speed: float) -> list[float]:
    """導演規劃的鏡頭邊界（秒）：這些時間點附近的畫面突跳是預期的切換。"""
    plan = load(ROOT / src / "data" / "director" / f"{seq}.json")
    if not plan:
        return []
    fps = tl["fps"]
    out = []
    sc = {s["id"]: s for s in tl.get("scenes", [])}
    for s in plan.get("scenes", []):
        t = sc.get(s.get("id"))
        if not t:
            continue
        for sh_ in s.get("shots") or []:
            for key in ("from", "to"):
                at, off = sh_.get(key), 0.0
                if isinstance(at, dict):
                    at, off = at.get("anchor"), float(at.get("offset", 0))
                a = (t.get("anchors") or {}).get(at) if isinstance(at, str) else None
                if a:
                    out.append((a["frame"] / fps + off) / speed)
    return out


def check_picture(video: Path, tl: dict, seq: str, src: str, fps: float, speed: float) -> list[dict]:
    diffs, stds = frame_stats(video, fps)
    n = len(stds)
    bounds = scene_bounds(tl, speed)
    cuts = planned_cuts(seq, src, tl, speed)
    near = lambda t, arr, tol: any(abs(t - x) <= tol for x in arr)  # noqa: E731
    dur = n / fps
    out = []

    # 1) 空白／單色畫面
    blanks, i = [], 0
    while i < n:
        if stds[i] < 2.2:
            j = i
            while j < n and stds[j] < 2.2:
                j += 1
            a, b = i / fps, j / fps
            # 轉場（場景交界 1 秒內、不超過 1 秒）與片頭片尾 0.5 秒不算
            if b - a >= 0.4 and not (b - a <= 1.0 and near((a + b) / 2, bounds, 1.0)) and a > 0.5 and b < dur - 0.5:
                blanks.append({"from": round(a, 2), "to": round(b, 2), "seconds": round(b - a, 2)})
            i = j
        else:
            i += 1
    out.append(chk("blank", "空白／單色畫面", "fail" if blanks else "pass",
                   f"{len(blanks)} 段" if blanks else "沒有超過 0.4 秒的空白畫面", [f"{fmt_t(x['from'])}–{fmt_t(x['to'])}（{x['seconds']}s）" for x in blanks], spans=blanks))

    # 2) 動畫卡頓：運動中的重複幀
    stut = []
    for k in range(2, n - 2):
        d = diffs[k]
        around = [diffs[k - 2], diffs[k - 1], diffs[k + 1], diffs[k + 2]]
        if d < 0.02 and min(around) > 0.6:
            t = k / fps
            if not near(t, bounds, 0.6):
                stut.append(round(t, 3))
    # 連續的只算一次
    groups = []
    for t in stut:
        if not groups or t - groups[-1][-1] > 0.25:
            groups.append([t])
        else:
            groups[-1].append(t)
    st = "pass" if not groups else "warn" if len(groups) <= 3 else "fail"
    out.append(chk("stutter", "動畫卡頓（運動中的重複幀）", st, f"{len(groups)} 處" if groups else "沒有偵測到運動中的重複幀", [fmt_t(g[0]) for g in groups[:40]], count=len(groups)))

    # 3) 攝影機／畫面突跳：非場景交界、非規劃切點的整幅變化
    jumps = []
    win = max(3, int(fps * 0.5))
    for k in range(win, n - 1):
        local = sorted(diffs[k - win:k])
        med = local[len(local) // 2]
        if diffs[k] > 26 and diffs[k] > 9 * (med + 0.4):
            t = k / fps
            if not near(t, bounds, 0.75) and not near(t, cuts, 0.5):
                if not jumps or t - jumps[-1]["t"] > 0.4:
                    jumps.append({"t": round(t, 2), "diff": round(diffs[k], 1), "before": round(med, 2)})
    out.append(chk("camera", "攝影機異常／畫面突跳（規劃以外的硬切）", "pass" if not jumps else "warn" if len(jumps) <= 2 else "fail",
                   f"{len(jumps)} 處" if jumps else "沒有規劃以外的畫面突跳", [f"{fmt_t(j['t'])}（變化量 {j['diff']}，之前 {j['before']}）" for j in jumps[:40]], jumps=jumps))
    # 動態統計（給報告與新舊比較用）
    moving = sum(1 for d in diffs if d > 0.25) / max(1, n)
    out.append(chk("motion", "畫面動態", "pass" if moving > 0.55 else "warn", f"{moving:.0%} 的幀有可見的運動；平均幀間變化 {sum(diffs) / max(1, n):.2f}", motionRatio=round(moving, 4), meanDiff=round(sum(diffs) / max(1, n), 3)))
    return out


# ---------------------------------------------------------------- 音畫同步

def envelope(path: Path, start: float, dur: float, rate: int = 400) -> list[float]:
    r = sh(["ffmpeg", "-hide_banner", "-v", "error", "-ss", f"{start:.3f}", "-t", f"{dur:.3f}", "-i", str(path), "-vn", "-ac", "1", "-ar", "8000", "-f", "s16le", "-"], binary=True)
    if r.returncode != 0 or not r.stdout:
        return []
    import array
    a = array.array("h")
    a.frombytes(r.stdout[: len(r.stdout) // 2 * 2])
    hop = 8000 // rate
    return [sum(abs(x) for x in a[i:i + hop]) / hop for i in range(0, len(a) - hop, hop)]


def check_mux_sync(video: Path, mix: Path, total: float, fps: float, speed: float) -> dict:
    title = "音畫同步（成片音軌 vs 混音檔）"
    if not mix.exists():
        return chk("sync", title, "warn", f"找不到混音檔 {mix.name}，略過")
    if speed != 1.0:
        return chk("sync", title, "pass", "倍速版（音訊經 atempo 處理），略過逐樣本比對")
    rate, worst, lags = 400, 0.0, []
    for frac in (0.12, 0.5, 0.85):
        st = max(0.0, total * frac - 6)
        a, b = envelope(video, st, 12, rate), envelope(mix, st, 12, rate)
        m = min(len(a), len(b))
        if m < rate * 4:
            continue
        a, b = a[:m], b[:m]
        ma, mb = sum(a) / m, sum(b) / m
        a, b = [x - ma for x in a], [x - mb for x in b]
        best, best_lag = -1e18, 0
        for lag in range(-rate // 4, rate // 4 + 1):  # ±250 ms
            s = sum(a[i] * b[i - lag] for i in range(max(0, lag), min(m, m + lag)))
            if s > best:
                best, best_lag = s, lag
        ms = 1000.0 * best_lag / rate
        lags.append(round(ms, 1))
        worst = max(worst, abs(ms))
    if not lags:
        return chk("sync", title, "warn", "無法取得可比對的音訊片段")
    frame_ms = 1000.0 / fps
    # AAC 編碼延遲通常由容器補償；容許一幀再加 25 ms
    st = "pass" if worst <= frame_ms + 25 else "warn" if worst <= 2 * frame_ms + 40 else "fail"
    return chk("sync", title, st, f"三個取樣點的時間差 {lags} ms（一幀 = {frame_ms:.1f} ms）", lagsMs=lags)


# ---------------------------------------------------------------- 彙整

def summarize_external(cid: str, title: str, data: dict | None, missing: str, how: str) -> dict:
    if data is None:
        return chk(cid, title, "warn", f"{missing}（{how}）")
    checks = data.get("checks") or data.get("results") or []
    if isinstance(checks, dict):
        checks = [{"id": k, **(v if isinstance(v, dict) else {"status": v})} for k, v in checks.items()]
    norm = lambda s: str(s or "").lower()  # noqa: E731
    fails = [c for c in checks if norm(c.get("status")) in ("fail", "failed", "error")]
    warns = [c for c in checks if norm(c.get("status")) in ("warn", "warning")]
    ok = data.get("ok")
    status = "fail" if fails or ok is False else "warn" if warns else "pass"
    items = [f"✗ {c.get('title') or c.get('id')}：{c.get('detail') or c.get('message') or ''}" for c in fails] + \
            [f"! {c.get('title') or c.get('id')}：{c.get('detail') or c.get('message') or ''}" for c in warns]
    return chk(cid, title, status, f"{len(checks)} 項檢查：{len(fails)} 項不合格、{len(warns)} 項警告", items[:40])


def check_models(seq: str, src: str) -> tuple[dict, set[str]]:
    title = "3D 模型（穿模、材質遺失、比例、結構）"
    plan = load(ROOT / src / "data" / "director" / f"{seq}.json") or {}
    used = {m for s in plan.get("scenes", []) for sh_ in s.get("shots") or [] for m in sh_.get("models") or []}
    # always check all models again: a stale or partial report (one model only) must not decide the result
    r = sh([PY, str(ROOT / "scripts" / "model_qa.py")]) if (ROOT / "scripts" / "model_qa.py").exists() else None
    q = load(ROOT / "out" / "qa" / "models.json")
    if q is None:
        if q is None:
            return chk("models", title, "warn" if not used else "fail", "沒有模型檢查結果（執行 py -3.11 scripts/model_qa.py）" + (f"：{(r.stdout or '')[-200:]}" if r else "")), used
    models = q.get("models") or {}
    if isinstance(models, list):
        models = {m.get("id"): m for m in models}
    items, worst = [], "pass"
    for mid in sorted(used or models.keys()):
        m = models.get(mid)
        if m is None:
            items.append(f"✗ {mid}：這部片用到，但沒有檢查結果")
            worst = "fail"
            continue
        st = str(m.get("status") or ("pass" if m.get("ok", True) else "fail")).lower()
        probs = [f"{c.get('id') or c.get('check')}：{c.get('detail') or c.get('message') or ''}" for c in (m.get("checks") or []) if str(c.get("status") or c.get("level")).lower() in ("fail", "warn")]
        if st == "fail":
            worst = "fail"
            items.append(f"✗ {mid}：" + "；".join(probs)[:300])
        elif st == "warn" or probs:
            worst = "warn" if worst == "pass" else worst
            items.append(f"! {mid}：" + "；".join(probs)[:300])
    return chk("models", title, worst, f"這部片使用 {len(used)} 個模型" + ("，全部通過" if worst == "pass" else ""), items, used=sorted(used)), used


def check_licenses(used_models: set[str], mixname: str) -> dict:
    title = "外部素材授權紀錄"
    items, bad = [], 0
    man = load(ROOT / "public" / "assets" / "models" / "manifest.json") or {}
    for mid in sorted(used_models):
        lic = (man.get("models", {}).get(mid) or {}).get("license") or {}
        if not lic.get("type") or not (lic.get("proof") or lic.get("url") or lic.get("source")):
            bad += 1
            items.append(f"✗ 模型 {mid}：沒有授權類型或出處／證明")
    lib = {}
    for name in ("library.json", "library.user.json"):
        d = load(ROOT / "public" / "assets" / "library" / name) or {}
        for it in d.get("items", d if isinstance(d, list) else []):
            lib[it["id"]] = it
    used_audio: set[str] = set()
    score = load(ROOT / "out" / "audio" / f"{mixname}.score.json") or {}
    for cue in score.get("cues", []):
        for k in ("track", "trackId", "id"):
            if isinstance(cue.get(k), str):
                used_audio.add(cue[k])
                break
    cues = load(ROOT / "out" / "audio" / f"{mixname}.cues.json") or []
    for cue in cues if isinstance(cues, list) else cues.get("cues", []):
        if isinstance(cue.get("id"), str):
            used_audio.add(cue["id"])
    known = 0
    for aid in sorted(used_audio):
        it = lib.get(aid)
        if it is None:
            continue  # cue 編號等非素材 id
        known += 1
        lic = it.get("license") or {}
        if not lic.get("type"):
            bad += 1
            items.append(f"✗ 音訊 {aid}：沒有授權紀錄")
        elif lic.get("type") not in ("original", "own", "cc0", "public-domain", "cc-by", "commercial-ok"):
            bad += 1
            items.append(f"✗ 音訊 {aid}：授權類型「{lic.get('type')}」不在允許商業使用的清單中")
    if not used_models and not known:
        return chk("licenses", title, "warn", "找不到這部片的素材清單（導演規劃或配樂報告不存在）")
    return chk("licenses", title, "fail" if bad else "pass", f"模型 {len(used_models)} 個、音樂與音效 {known} 個" + ("，全部有授權紀錄" if not bad else f"；{bad} 個缺少授權"), items)


def check_gpu(tag: str | None, video: Path) -> dict:
    title = "GPU 記憶體（渲染）"
    rep_dir = ROOT / "out" / "reports"
    rep = None
    if tag:
        rep = load(rep_dir / f"{tag}.json")
    elif rep_dir.exists():
        # 找輸出檔名相同的最新報告
        for p in sorted(rep_dir.glob("*.json"), key=lambda x: -x.stat().st_mtime):
            d = load(p)
            if d and Path(str(d.get("output", ""))).name == video.name:
                rep = d
                break
    if not rep:
        return chk("gpu", title, "warn", "找不到這支影片的渲染報告（out/reports/*.json）")
    v = rep.get("vram") or {}
    ev = v.get("oomEvents") or []
    peak, total, cap = v.get("peakMiB"), v.get("totalMiB"), v.get("capMiB")
    items = [f"{e.get('segment')}：{e.get('kind')}，並行 {e.get('concurrency')} → {e.get('next')}（VRAM {e.get('vramUsedMiB')} MiB）" for e in ev]
    if peak is None:
        return chk("gpu", title, "pass" if not ev else "warn", "沒有 VRAM 遙測（非 NVIDIA 或 CPU 渲染）" + (f"；發生 {len(ev)} 次重試" if ev else ""), items)
    frac = peak / total if total else 0
    st = "warn" if ev or frac > 0.97 else "pass"
    r = rep.get("render") or {}
    return chk("gpu", title, st, f"VRAM 峰值 {peak}/{total} MiB（{frac:.0%}；上限 {cap} MiB），每分頁約 {v.get('perTabMiB')} MiB；"
               f"記憶體不足／context 遺失 {len(ev)} 次{'（已自動降低並行並完成）' if ev else ''}；GPU 平均 {r.get('gpuAvg', 0):.0f}%、最高 {r.get('tempMaxC')}°C、熱降頻取樣 {r.get('throttledSamples')}",
               items, peakMiB=peak, totalMiB=total, oomEvents=len(ev), renderSeconds=(rep.get("seconds") or {}).get("render"), totalSeconds=(rep.get("seconds") or {}).get("total"),
               frames=rep.get("frames"), encoder=rep.get("encoder"), gpuAvg=r.get("gpuAvg"))


def check_director(seq: str, src: str) -> dict:
    title = "導演規劃與 3D 畫面比例"
    if not (ROOT / src / "data" / "director" / f"{seq}.json").exists():
        return chk("director", title, "warn", "這一集沒有導演規劃（v0.3 以前的集數）")
    r = sh([PY, str(ROOT / "scripts" / "director_plan.py"), "validate", "--seq", seq, "--src", src, "--check-acts", "--json"])
    try:
        d = json.loads(r.stdout.strip().splitlines()[-1])
    except (json.JSONDecodeError, IndexError):
        return chk("director", title, "fail", f"director_plan.py 沒有輸出結果：{(r.stdout + r.stderr)[-300:]}")
    s = d["stats"]
    ra = s["ratio"]
    st = "fail" if d["errors"] else "warn" if d["warnings"] else "pass"
    return chk("director", title, st, f"3D {ra['3d']:.0%}＋混合 {ra['hybrid']:.0%}＝{s['ratio3d']:.0%}（參考目標 {s.get('target3d')}）｜2D {ra['2d']:.0%}｜配樂情緒 {len(s['moods'])} 種｜{len(d['errors'])} 個錯誤、{len(d['warnings'])} 個警告",
               [f"✗ {e}" for e in d["errors"]] + [f"! {w}" for w in d["warnings"]], ratio3d=s["ratio3d"], ratio=ra, moods=s["moods"], timing=s["timing"])


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("video")
    ap.add_argument("--seq", required=True)
    ap.add_argument("--src", default="src")
    ap.add_argument("--mix-name")
    ap.add_argument("--report-tag")
    ap.add_argument("--speed", type=float, default=None)
    ap.add_argument("--skip-audio-qa", action="store_true", help="不重新執行 qa_audio.py，只讀取既有結果")
    a = ap.parse_args()
    video = Path(a.video)
    if not video.is_absolute():
        video = (Path.cwd() / video).resolve()
    if not video.exists() or video.stat().st_size == 0:
        print(f"[QA 錯誤] 找不到影片或檔案是空的：{video}", file=sys.stderr)
        return 2
    tl_all = load(ROOT / a.src / "data" / "timeline.generated.json") or {}
    if a.seq not in tl_all:
        print(f"[QA 錯誤] 時間軸中沒有 {a.seq}", file=sys.stderr)
        return 2
    tl = tl_all[a.seq]
    mixname = a.mix_name or a.seq
    pr = sh(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=avg_frame_rate:format=duration", "-of", "json", str(video)])
    info = json.loads(pr.stdout)
    num, den = info["streams"][0]["avg_frame_rate"].split("/")
    fps = float(num) / float(den)
    dur = float(info["format"]["duration"])
    tdur = tl.get("duration", tl["totalFrames"] / tl["fps"])
    speed = a.speed or next((k for k in (1.0, 1.25, 1.5, 2.0) if abs(tdur / dur - k) / k < 0.01), 1.0)
    print(f"[QA·v0.4] {video.name}｜{a.seq}｜{fps:.0f} fps｜{dur:.1f}s｜倍速 {speed}")
    checks: list[dict] = []
    try:
        checks += check_picture(video, tl, a.seq, a.src, fps, speed)
    except Exception as e:  # noqa: BLE001
        checks.append(chk("blank", "畫面分析", "fail", f"無法分析畫面：{e}"))
    mix = ROOT / "public" / (tl.get("mix") or f"assets/audio/mix/{mixname}.wav")
    checks.append(check_mux_sync(video, mix, dur, fps, speed))
    mchk, used = check_models(a.seq, a.src)
    checks.append(mchk)
    # 聲音：重新執行 qa_audio.py（含成片音軌），再彙整
    qa_audio = ROOT / "scripts" / "qa_audio.py"
    if qa_audio.exists() and not a.skip_audio_qa:
        sh([PY, str(qa_audio), "--seq", a.seq, "--src", a.src, "--mix-name", mixname, "--video", str(video)])
    checks.append(summarize_external("audio", "聲音（BGM 音量、音效同步、削波、音樂截斷、配音停頓、字幕同步）", load(ROOT / "out" / "qa" / f"{mixname}.audio.json"),
                                     "沒有音訊檢查結果", f"py -3.11 scripts/qa_audio.py --seq {a.seq}"))
    checks.append(check_licenses(used, mixname))
    checks.append(check_gpu(a.report_tag, video))
    checks.append(check_director(a.seq, a.src))
    det = load(ROOT / "out" / "qa" / "engine3d-determinism.json")
    if det is not None:
        bad = [f for f in det.get("frames", []) if not f.get("ok")]
        checks.append(chk("determinism", "3D 逐幀確定性", "pass" if det.get("ok") else "fail",
                          f"{det.get('comp')}：{len(det.get('frames', []))} 幀，獨立渲染與依序渲染{'一致（' + str(sum(1 for f in det.get('frames', []) if f.get('identical', True))) + ' 幀逐位元相同，其餘在 1 個色階以內）' if det.get('ok') else f'有 {len(bad)} 幀不同'}", [f"幀 {f['frame']}" for f in bad]))
    fails = [c for c in checks if c["status"] == "fail"]
    warns = [c for c in checks if c["status"] == "warn"]
    result = {"video": video.name, "seq": a.seq, "fps": fps, "duration": dur, "ok": not fails, "fail": len(fails), "warn": len(warns), "checks": checks}
    qa = ROOT / "out" / "qa"
    qa.mkdir(parents=True, exist_ok=True)
    (qa / f"{video.stem}.cinematic.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    icon = {"pass": "✓", "warn": "!", "fail": "✗"}
    md = [f"# 擴充 QA（v0.4）：{video.name}", "", f"結果：**{'通過' if not fails else '不合格'}**（不合格 {len(fails)}、警告 {len(warns)}、共 {len(checks)} 項）", "",
          "| | 項目 | 結果 |", "|---|---|---|"]
    md += [f"| {icon[c['status']]} | {c['title']} | {c['detail']} |" for c in checks]
    for c in checks:
        if c["items"]:
            md += ["", f"### {c['title']}", ""] + [f"- {x}" for x in c["items"]]
    (qa / f"{video.stem}.cinematic.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    for c in checks:
        print(f"  {icon[c['status']]} {c['title']}：{c['detail']}")
        for x in c["items"][:8]:
            print(f"      {x}")
    print(f"[QA·v0.4] {'通過' if not fails else '不合格'}：不合格 {len(fails)}、警告 {len(warns)} → out/qa/{video.stem}.cinematic.md")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
