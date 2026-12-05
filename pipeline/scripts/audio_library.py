"""
音訊素材庫（v0.4.0）：python scripts/audio_library.py <指令>

  list [--kind music|sfx|ambience] [--mood X] [--json]     列出內建＋使用者素材
  analyze <檔案> [--json]                                   長度、響度、真峰值、BPM 與拍點估計
  import <檔案> --mood a[,b] --license-type cc0|cc-by|commercial-ok|own|public-domain --author .. --source-url ..
         [--proof 檔] [--title ..] [--kind music|sfx|ambience] [--id ..]
                                                            匯入使用者音訊（必須附授權資料）
  remove <id>                                               移除使用者素材
  verify                                                    每個素材的檔案與授權紀錄都存在（否則結束碼 1）
  licenses [--md out/licenses/AUDIO_LICENSES.md]            授權／出處報告
  build                                                     （開發用）合併 assets_audio/gen/parts/*.json → library.json

本檔同時是其他音訊腳本共用的模組：ffmpeg 包裝、PCM 讀寫、響度量測、素材庫載入、純 Python 的 BPM 估計。
只用 Python 3.11 標準函式庫＋ffmpeg／ffprobe。
"""
from __future__ import annotations

import argparse
import array
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PUBLIC = ROOT / "public"
LIB_DIR = Path(os.environ.get("PIKARA_AUDIO_LIBRARY") or (PUBLIC / "assets" / "library"))
SR = 48000
MOODS = ("tech_electronic", "cinematic_epic", "suspense", "light_humor", "retro_history", "calm_science", "build_up", "outro_summary")
MOOD_ZH = {"tech_electronic": "科技電子", "cinematic_epic": "電影史詩", "suspense": "懸疑緊張", "light_humor": "輕鬆幽默",
           "retro_history": "歷史復古", "calm_science": "平靜科普", "build_up": "情緒漸強", "outro_summary": "結尾總結"}
LICENSE_TYPES = ("cc0", "cc-by", "commercial-ok", "own", "public-domain")
MUSIC_REF_LUFS = -20.0  # every music/ambience item is brought to this before the engine applies its own gains

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass


class AudioError(Exception):
    """可預期的錯誤：以繁體中文訊息結束，不顯示 Traceback。"""


# ---------------- ffmpeg ----------------

def ff(args: list[str], capture: bool = False) -> str:
    try:
        r = subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", "-y", *args], capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=ROOT)
    except FileNotFoundError:
        raise AudioError("找不到 ffmpeg。請安裝 ffmpeg 並加入 PATH，例如：winget install Gyan.FFmpeg")
    if r.returncode != 0:
        raise AudioError(f"ffmpeg 失敗：{' '.join(args)[:500]}\n{r.stderr[-2000:]}")
    return r.stderr if capture else ""


def decode(path: Path | str, sr: int = SR, ch: int = 2, af: str | None = None, extra: list[str] | None = None) -> array.array:
    """任何音檔 → 交錯的 s16 array（ffmpeg 解碼到 stdout）。"""
    cmd = ["ffmpeg", "-hide_banner", "-nostdin", "-v", "error", *(extra or []), "-i", str(path)]
    if af:
        cmd += ["-af", af]
    cmd += ["-f", "s16le", "-acodec", "pcm_s16le", "-ac", str(ch), "-ar", str(sr), "-"]
    try:
        r = subprocess.run(cmd, capture_output=True, cwd=ROOT)
    except FileNotFoundError:
        raise AudioError("找不到 ffmpeg。請安裝 ffmpeg 並加入 PATH，例如：winget install Gyan.FFmpeg")
    if r.returncode != 0:
        raise AudioError(f"無法解碼音檔 {path}：{r.stderr.decode('utf-8', 'replace')[-600:]}")
    a = array.array("h")
    a.frombytes(r.stdout[: len(r.stdout) // (2 * ch) * 2 * ch])
    if sys.byteorder == "big":
        a.byteswap()
    return a


def write_wav(path: Path | str, pcm: array.array, ch: int = 2, sr: int = SR) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    if sys.byteorder == "big":
        pcm = array.array("h", pcm)
        pcm.byteswap()
    with wave.open(str(path), "wb") as w:
        w.setnchannels(ch)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm.tobytes())


def read_wav(path: Path | str, start: int = 0, frames: int | None = None) -> tuple[array.array, int, int]:
    """讀我們自己寫的 16-bit WAV（可只讀一段）。回傳 (pcm, 聲道數, 取樣率)。"""
    with wave.open(str(path), "rb") as w:
        ch, sr, n = w.getnchannels(), w.getframerate(), w.getnframes()
        if w.getsampwidth() != 2:
            raise AudioError(f"{path} 不是 16-bit WAV")
        start = max(0, min(n, start))
        w.setpos(start)
        raw = w.readframes(n - start if frames is None else max(0, min(frames, n - start)))
    a = array.array("h")
    a.frombytes(raw)
    if sys.byteorder == "big":
        a.byteswap()
    return a, ch, sr


def wav_frames(path: Path | str) -> int:
    with wave.open(str(path), "rb") as w:
        return w.getnframes()


def probe_duration(path: Path | str) -> float:
    try:
        r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)], capture_output=True, text=True)
    except FileNotFoundError:
        raise AudioError("找不到 ffprobe。請安裝 ffmpeg（含 ffprobe）並加入 PATH")
    try:
        return float(r.stdout.strip())
    except ValueError:
        raise AudioError(f"無法讀取音檔：{path}")


def ebur128(path: Path | str, af: str | None = None, series: bool = False):
    """回傳 (整體 LUFS, 真峰值 dBTP)；series=True 時再加上 [(t, momentary, short-term)]。靜音檔的 LUFS 為 -70。"""
    chain = (af + "," if af else "") + "ebur128=peak=true"
    err = ff(["-i", str(path), "-af", chain, "-f", "null", "-"], capture=True)
    summ = err[err.rfind("Summary:"):] if "Summary:" in err else err
    mi = re.search(r"I:\s+(-?[\d.]+|-?inf|nan) LUFS", summ)
    mp = re.search(r"Peak:\s+(-?[\d.]+|-?inf|nan) dBFS", summ)

    def num(m, low):
        try:
            v = float(m.group(1)) if m else low
        except ValueError:
            v = low
        return low if (math.isinf(v) or math.isnan(v) or v < low) else v

    i, tp = num(mi, -70.0), num(mp, -120.0)
    if not series:
        return i, tp
    rows = []
    for m in re.finditer(r"t:\s*([\d.]+)\s+TARGET:.*?M:\s*(-?[\d.]+|-?inf|nan)\s+S:\s*(-?[\d.]+|-?inf|nan)", err):
        def f(s):
            try:
                v = float(s)
            except ValueError:
                return -120.0
            return -120.0 if (math.isinf(v) or math.isnan(v)) else max(-120.0, v)
        rows.append((float(m.group(1)), f(m.group(2)), f(m.group(3))))
    return i, tp, rows


def db(x: float) -> float:
    return 20 * math.log10(x) if x > 1e-9 else -180.0


def lin(d: float) -> float:
    return 10 ** (d / 20)


def sha_file(path: Path, n: int = 16) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()[:n]


def sha_text(*parts) -> str:
    return hashlib.sha256("|".join(json.dumps(p, ensure_ascii=False, sort_keys=True, default=str) for p in parts).encode("utf-8")).hexdigest()[:16]


# ---------------- 素材庫 ----------------

def load_library(include_user: bool = True) -> dict[str, dict]:
    """library.json（內建）＋ library.user.json（使用者匯入）。每個項目加上 _dir（檔案的根目錄）與 _user。"""
    items: dict[str, dict] = {}
    for name, user in (("library.json", False), ("library.user.json", True)):
        p = LIB_DIR / name
        if not p.is_file() or (user and not include_user):
            continue
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except json.JSONDecodeError as e:
            raise AudioError(f"{p.name} 不是有效的 JSON：{e}")
        for it in data.get("items", []):
            it = dict(it)
            it["_dir"], it["_user"] = LIB_DIR, user
            items[it["id"]] = it
    return items


def library_hash(lib: dict[str, dict]) -> str:
    return sha_text(sorted((i["id"], i.get("file"), i.get("bpm"), i.get("samples") or i.get("bodySamples"), (i.get("generator") or {}).get("sha"),
                            i.get("mood")) for i in lib.values()))


def item_path(item: dict, part: str | None = None) -> Path:
    rel = item[part]["file"] if part else item["file"]
    return Path(item["_dir"]) / rel


def has_license(item: dict) -> bool:
    lic = item.get("license") or {}
    if not lic.get("type") or not lic.get("author"):
        return False
    return bool(lic.get("proof") or lic.get("sourceUrl") or lic.get("spdx"))


def item_pcm(item: dict, part: str | None = None) -> array.array:
    """解碼素材並依清單裁成精確的取樣長度（去掉 AAC 編碼用的前後墊片）。48 kHz 立體聲交錯。"""
    meta = item[part] if part else item
    pcm = decode(item_path(item, part))
    pad = int(meta.get("padSamples") or 0) + int(meta.get("codecDelaySamples") or 0)
    n = meta.get("samples") or (item.get("bodySamples") if not part else None)
    if n is None:
        return pcm[pad * 2:]
    out = pcm[pad * 2:(pad + int(n)) * 2]
    if len(out) < int(n) * 2:
        out.extend(array.array("h", bytes((int(n) * 2 - len(out)) * 2)))
    return out


# ---------------- BPM／拍點估計（純 Python） ----------------

ENV_SR = 11025
ENV_HOP = 64  # → 172.27 Hz


def onset_envelope(path: Path | str, max_seconds: float = 150.0) -> tuple[list[float], list[float], float]:
    """回傳 (onset 強度, 低頻能量, 每秒幀數)。ffmpeg 解成 3 聲道：全頻／低頻(<200Hz)／高頻(>2.5kHz)，各自取對數能量的正向差分。"""
    fc = ("[0:a]aformat=channel_layouts=mono,asplit=3[a][b][c];[b]lowpass=f=200[l];[c]highpass=f=2500[h];"
          "[a][l][h]amerge=inputs=3[o]")
    cmd = ["ffmpeg", "-hide_banner", "-nostdin", "-v", "error", "-t", f"{max_seconds}", "-i", str(path), "-filter_complex", fc, "-map", "[o]",
           "-f", "s16le", "-acodec", "pcm_s16le", "-ar", str(ENV_SR), "-"]
    try:
        r = subprocess.run(cmd, capture_output=True, cwd=ROOT)
    except FileNotFoundError:
        raise AudioError("找不到 ffmpeg")
    if r.returncode != 0:
        raise AudioError(f"無法解碼音檔 {path}：{r.stderr.decode('utf-8', 'replace')[-400:]}")
    a = array.array("h")
    a.frombytes(r.stdout[: len(r.stdout) // 6 * 6])
    step = ENV_HOP * 3
    n = len(a) // step
    bands = []
    for c in range(3):
        ch = a[c::3]
        e = [sum(map(abs, ch[i * ENV_HOP:(i + 1) * ENV_HOP])) / ENV_HOP for i in range(n)]
        # trailing 8-hop (~46 ms) mean: a low note's own waveform must not look like a train of onsets
        sm = [0.0] * n
        run = 0.0
        for i in range(n):
            run += e[i] - (e[i - 8] if i >= 8 else 0.0)
            sm[i] = run / 8
        bands.append([math.log1p(v) for v in sm])
    onset = [0.0] * n
    for b, w in zip(bands, (1.0, 1.5, 1.0)):
        for i in range(2, n):
            d = (b[i] - b[i - 2]) * 0.5 - 0.02
            if d > 0:
                onset[i] += w * d
    # 3-tap smoothing: beat periods are rarely a whole number of frames, the autocorrelation peaks must not be one frame wide
    onset = [0.0] + [0.25 * onset[i - 1] + 0.5 * onset[i] + 0.25 * onset[i + 1] for i in range(1, n - 1)] + [0.0] if n > 2 else onset
    return onset, bands[1], ENV_SR / ENV_HOP


def _acf(x: list[float], lag: int) -> float:
    n = len(x) - lag
    return sum(map(float.__mul__, x[:n], x[lag:lag + n])) / max(1, n)


def estimate_tempo(path: Path | str, lo: float = 60.0, hi: float = 180.0) -> dict:
    """BPM、第一個重拍位置與信心值（0..1）。
    自相關＋倍數梳狀加權（解決倍／半速歧義，並有以 110 BPM 為中心的先驗）→ 脈衝列找相位 → 對實際 onset 峰做線性迴歸精修週期。"""
    onset, low, fr = onset_envelope(path)
    n = len(onset)
    if n < fr * 4:
        return {"bpm": None, "confidence": 0.0, "firstBeat": 0.0, "firstDownbeat": 0.0, "reason": "音檔太短"}
    mean = sum(onset) / n
    x = [v - mean for v in onset]
    var = _acf(x, 0) or 1e-9
    max_lag = int(fr * 60 / lo * 4) + 2
    max_lag = min(max_lag, n // 2)
    ac = [_acf(x, k) / var for k in range(max_lag + 1)]

    def ac_at(lag: float) -> float:
        i = int(lag)
        if i + 1 > max_lag:
            return 0.0
        f = lag - i
        return ac[i] * (1 - f) + ac[i + 1] * f

    best, scores = None, []
    bpm = lo
    while bpm <= hi + 1e-9:
        lag = fr * 60 / bpm
        s = ac_at(lag) + 0.6 * ac_at(2 * lag) + 0.4 * ac_at(4 * lag) - 0.25 * ac_at(lag * 1.5) - 0.2 * ac_at(lag * 0.5)
        s *= math.exp(-0.5 * (math.log2(bpm / 110.0) / 0.75) ** 2) * 0.5 + 0.5
        scores.append((s, bpm))
        if best is None or s > best[0]:
            best = (s, bpm)
        bpm += 0.5
    s0, bpm0 = best
    # confidence: how far the winner stands above tempi that are not its neighbours / simple multiples
    others = [s for s, b in scores if min(abs(math.log2(b / bpm0) - k) for k in (-1, -0.585, 0, 0.585, 1)) > 0.06]
    rival = max(others) if others else 0.0
    conf = max(0.0, min(1.0, (s0 - max(0.0, rival)) / (abs(s0) + 1e-9) * 1.4)) if s0 > 0.02 else 0.0
    conf = min(conf, max(0.0, min(1.0, s0 / 0.25)))
    # absolute periodicity: noise and free-time music have (almost) no autocorrelation at the beat period, whatever wins the ranking
    lag0 = fr * 60 / bpm0
    conf = min(conf, max(0.0, min(1.0, ((ac_at(lag0) + ac_at(2 * lag0)) / 2 - 0.06) / 0.12)))

    period = fr * 60 / bpm0

    def phase_of(per: float) -> float:
        bins = max(8, int(per))
        acc = [0.0] * bins
        for i, v in enumerate(onset):
            acc[int((i % per) / per * bins) % bins] += v
        k = max(range(bins), key=lambda j: acc[j] + 0.5 * (acc[j - 1] + acc[(j + 1) % bins]))
        return k / bins * per

    phase = phase_of(period)
    for _ in range(3):  # refine the period by regressing real onset peaks against beat index
        ks, ts, ws = [], [], []
        win = max(1, int(period * 0.14))
        k = 0
        while True:
            c = phase + k * period
            if c >= n - win - 1:
                break
            i0 = max(1, int(round(c)) - win)
            i1 = min(n - 1, int(round(c)) + win)
            j = max(range(i0, i1 + 1), key=lambda q: onset[q])
            if onset[j] > mean * 1.5:
                # parabolic interpolation of the peak position
                a_, b_, c_ = onset[j - 1], onset[j], onset[min(n - 1, j + 1)]
                den = a_ - 2 * b_ + c_
                off = 0.5 * (a_ - c_) / den if abs(den) > 1e-9 else 0.0
                ks.append(k)
                ts.append(j + max(-0.5, min(0.5, off)))
                ws.append(onset[j])
            k += 1
        if len(ks) < 8:
            break
        sw = sum(ws)
        mk = sum(w * a for w, a in zip(ws, ks)) / sw
        mt = sum(w * a for w, a in zip(ws, ts)) / sw
        den = sum(w * (a - mk) ** 2 for w, a in zip(ws, ks))
        if den <= 0:
            break
        slope = sum(w * (a - mk) * (b - mt) for w, a, b in zip(ws, ks, ts)) / den
        if abs(slope / period - 1) > 0.03:
            break
        period, phase = slope, (mt - slope * mk) % slope
    bpm_f = fr * 60 / period
    # downbeat: the beat phase (of 4) carrying the most low-band energy on the beat
    nb = int((n - phase) / period)
    sums = [0.0] * 4
    for k in range(nb):
        i = int(round(phase + k * period))
        if 0 <= i < n:
            sums[k % 4] += max(low[i:i + 4] or [0.0]) - (low[max(0, i - 4)])
    d = max(range(4), key=lambda j: sums[j])
    # hop centre → seconds; the flux at frame i reflects energy arriving in frame i
    first_beat = max(0.0, (phase + 0.0) / fr)
    return {"bpm": round(bpm_f, 2), "confidence": round(conf, 3), "firstBeat": round(first_beat, 4),
            "firstDownbeat": round(first_beat + d * period / fr, 4), "beatSeconds": round(period / fr, 5), "beatsCounted": nb,
            "coarseBpm": bpm0}


def analyze_file(path: Path | str) -> dict:
    p = Path(path)
    if not p.is_file():
        raise AudioError(f"找不到檔案：{path}")
    dur = probe_duration(p)
    i, tp = ebur128(p)
    out = {"file": str(p), "seconds": round(dur, 3), "lufs": round(i, 2), "truePeak": round(tp, 2)}
    out.update(estimate_tempo(p))
    return out


# ---------------- CLI ----------------

def _user_manifest() -> tuple[Path, dict]:
    p = LIB_DIR / "library.user.json"
    data = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {"version": 1, "items": []}
    return p, data


def cmd_list(a) -> int:
    lib = load_library()
    rows = [i for i in lib.values() if (not a.kind or i["kind"] == a.kind) and (not a.mood or a.mood in (i.get("mood") or []))]
    if a.json:
        print(json.dumps({"libraryDir": str(LIB_DIR), "items": [{k: v for k, v in i.items() if not k.startswith("_")} | {"user": i["_user"]} for i in rows]},
                         ensure_ascii=False, indent=2))
        return 0
    if not rows:
        print("（沒有符合的素材）" if lib else f"找不到素材庫：{LIB_DIR / 'library.json'}")
        return 0
    for i in sorted(rows, key=lambda r: (r["kind"], (r.get("mood") or [r.get("category") or ""])[0], r["id"])):
        if i["kind"] == "music":
            extra = f"{'、'.join(MOOD_ZH.get(m, m) for m in i.get('mood') or [])}  {i.get('bpm') or '?'} BPM  {i.get('key') or ''}  {i.get('bodySeconds') or i.get('seconds') or 0:.1f}s"
        else:
            extra = f"{i.get('category') or 'ambience'}  {i.get('seconds', 0):.2f}s" + (f"  onset {i.get('onsetMs')}ms" if i["kind"] == "sfx" else "")
        print(f"{i['kind']:<8} {i['id']:<30} {extra}  {'[使用者]' if i['_user'] else ''} {i.get('title') or ''}")
    print(f"共 {len(rows)} 項")
    return 0


def cmd_analyze(a) -> int:
    r = analyze_file(a.file)
    if a.json:
        print(json.dumps(r, ensure_ascii=False, indent=2))
    else:
        print(f"檔案：{r['file']}\n長度：{r['seconds']:.2f}s　響度：{r['lufs']:.1f} LUFS　真峰值：{r['truePeak']:.1f} dBTP")
        if r.get("bpm"):
            print(f"速度：{r['bpm']:.2f} BPM（信心 {r['confidence']:.2f}）　第一拍 {r['firstBeat']:.3f}s　第一個重拍 {r['firstDownbeat']:.3f}s")
        else:
            print(f"速度：無法估計（{r.get('reason', '節奏不明顯')}）")
    return 0


def cmd_import(a) -> int:
    src = Path(a.file)
    if not src.is_file():
        raise AudioError(f"找不到檔案：{a.file}")
    if not a.license_type or not a.author or not (a.source_url or a.proof):
        raise AudioError("匯入音訊必須提供授權資料：--license-type、--author，以及 --source-url 或 --proof（授權證明檔）。沒有授權紀錄的音訊不能用在影片中。")
    if a.license_type not in LICENSE_TYPES:
        raise AudioError(f"--license-type 必須是 {'／'.join(LICENSE_TYPES)}")
    kind = a.kind or "music"
    moods = [m.strip() for m in (a.mood or "").split(",") if m.strip()]
    if kind == "music":
        bad = [m for m in moods if m not in MOODS]
        if not moods or bad:
            raise AudioError(f"--mood 必須是下列之一（可用逗號指定多個）：{'、'.join(MOODS)}" + (f"；不認得：{'、'.join(bad)}" if bad else ""))
    if a.proof and not Path(a.proof).is_file():
        raise AudioError(f"找不到授權證明檔：{a.proof}")
    mp, data = _user_manifest()
    existing = {i["id"] for i in data["items"]} | set(load_library(False))
    base = re.sub(r"[^a-z0-9]+", "_", (a.id or src.stem).lower()).strip("_") or "track"
    iid = base if base.startswith("user_") else f"user_{base}"
    k = 2
    while iid in existing:
        iid, k = f"user_{base.removeprefix('user_')}_{k}", k + 1
    udir = LIB_DIR / "user"
    udir.mkdir(parents=True, exist_ok=True)
    ext = src.suffix.lower()
    dst = udir / (iid + (ext if ext in (".m4a", ".flac", ".ogg", ".opus") else (".flac" if kind == "sfx" else ".m4a")))
    if dst.suffix == ext:
        shutil.copyfile(src, dst)
    elif dst.suffix == ".flac":
        ff(["-i", str(src), "-vn", "-ac", "2", "-ar", str(SR), "-sample_fmt", "s16", "-c:a", "flac", str(dst)])
    else:
        ff(["-i", str(src), "-vn", "-ac", "2", "-ar", str(SR), "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(dst)])
    info = analyze_file(dst)
    lic = {"type": a.license_type, "author": a.author, "sourceUrl": a.source_url or "", "importedFrom": src.name, "sha": sha_file(dst)}
    if a.proof:
        ldir = udir / "licenses"
        ldir.mkdir(exist_ok=True)
        pd = ldir / f"{iid}{Path(a.proof).suffix.lower() or '.txt'}"
        shutil.copyfile(a.proof, pd)
        lic["proof"] = pd.relative_to(LIB_DIR).as_posix()
    item = {"id": iid, "kind": kind, "title": a.title or src.stem, "file": dst.relative_to(LIB_DIR).as_posix(), "user": True,
            "seconds": info["seconds"], "samples": int(round(info["seconds"] * SR)), "sampleRate": SR, "lufs": info["lufs"], "truePeak": info["truePeak"],
            "tags": ["user"], "license": lic}
    if kind == "music":
        item.update({"mood": moods, "bpm": info.get("bpm"), "bpmConfidence": info.get("confidence"), "firstDownbeat": info.get("firstDownbeat"),
                     "beatsPerBar": 4, "key": None, "energy": a.energy, "bodySeconds": info["seconds"], "playMode": "loop"})
    elif kind == "sfx":
        item.update({"category": a.category or "user", "onsetMs": a.onset_ms or 0.0, "align": "onset", "loop": False, "rmsDb": None, "peak": info["truePeak"]})
    else:
        item.update({"loop": True, "padSamples": 0})
    data["items"].append(item)
    mp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"已匯入 {iid}：{dst.relative_to(LIB_DIR).as_posix()}（{info['seconds']:.1f}s，{info['lufs']:.1f} LUFS"
          + (f"，{info['bpm']:.1f} BPM 信心 {info['confidence']:.2f}" if kind == "music" and info.get("bpm") else "") + f"；授權 {a.license_type}／{a.author}）")
    if kind == "music" and (not info.get("bpm") or info.get("confidence", 0) < 0.3):
        print("   ! 節奏不明顯：這首會以自由速度循環（交叉淡化），不做小節對齊")
    return 0


def cmd_remove(a) -> int:
    mp, data = _user_manifest()
    hit = [i for i in data["items"] if i["id"] == a.id]
    if not hit:
        raise AudioError(f"使用者素材庫沒有「{a.id}」（內建素材不能移除）")
    for i in hit:
        for rel in (i.get("file"), (i.get("license") or {}).get("proof")):
            if rel and (LIB_DIR / rel).is_file() and (LIB_DIR / "user") in (LIB_DIR / rel).parents:
                (LIB_DIR / rel).unlink()
    data["items"] = [i for i in data["items"] if i["id"] != a.id]
    mp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"已移除 {a.id}")
    return 0


def verify_problems(lib: dict[str, dict] | None = None) -> list[str]:
    lib = load_library() if lib is None else lib
    probs = []
    if not lib:
        probs.append(f"找不到素材庫清單：{LIB_DIR / 'library.json'}")
    for i in lib.values():
        files = [i.get("file")] + [(i.get(p) or {}).get("file") for p in ("intro", "end") if i.get(p)]
        for rel in files:
            if not rel or not (Path(i["_dir"]) / rel).is_file():
                probs.append(f"{i['id']}：缺少檔案 {rel}")
        if not has_license(i):
            probs.append(f"{i['id']}：缺少授權紀錄（type／author／proof 或 sourceUrl）")
        pr = (i.get("license") or {}).get("proof")
        if i["_user"] and pr and not (LIB_DIR / pr).is_file():
            probs.append(f"{i['id']}：授權證明檔不存在 {pr}")
    return probs


def cmd_verify(a) -> int:
    lib = load_library()
    probs = verify_problems(lib)
    by = {}
    for i in lib.values():
        by[i["kind"]] = by.get(i["kind"], 0) + 1
    print(f"素材庫：{LIB_DIR}　音樂 {by.get('music', 0)}、音效 {by.get('sfx', 0)}、環境音 {by.get('ambience', 0)}（使用者 {sum(1 for i in lib.values() if i['_user'])}）")
    for p in probs:
        print(f"   ✗ {p}")
    print("驗證通過：每個素材都有檔案與授權紀錄" if not probs else f"驗證失敗：{len(probs)} 個問題")
    return 1 if probs else 0


def cmd_licenses(a) -> int:
    lib = load_library()
    out = Path(a.md) if a.md else ROOT / "out" / "licenses" / "AUDIO_LICENSES.md"
    if not out.is_absolute():
        out = ROOT / out
    L = ["# 音訊素材授權報告", "", f"素材庫：`{LIB_DIR}`　共 {len(lib)} 項", "",
         "內建素材全部由本專案的程式合成（`assets_audio/gen/`），以 CC0-1.0 釋出，沒有第三方取樣。使用者匯入的素材依匯入時填寫的授權資料列出。", ""]
    for kind, title in (("music", "音樂"), ("sfx", "音效"), ("ambience", "環境音")):
        rows = sorted((i for i in lib.values() if i["kind"] == kind), key=lambda r: (not r["_user"], r["id"]))
        if not rows:
            continue
        L += [f"## {title}（{len(rows)}）", "", "| id | 標題 | 來源 | 授權 | 作者 | 出處／證明 |", "|---|---|---|---|---|---|"]
        for i in rows:
            lic = i.get("license") or {}
            L.append(f"| `{i['id']}` | {i.get('title') or ''} | {'使用者匯入' if i['_user'] else '內建（程式合成）'} | {lic.get('spdx') or lic.get('type') or '**缺少**'} | "
                     f"{lic.get('author') or '**缺少**'} | {lic.get('sourceUrl') or ''} {('`' + lic['proof'] + '`') if lic.get('proof') else ''} |")
        L.append("")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(L), encoding="utf-8")
    print(f"授權報告 → {out}")
    return 0


def cmd_build(a) -> int:
    parts = ROOT / "assets_audio" / "gen" / "parts"
    items = []
    for p in sorted(parts.glob("*.json")):
        items += json.loads(p.read_text(encoding="utf-8"))["items"]
    ids = [i["id"] for i in items]
    if len(ids) != len(set(ids)):
        raise AudioError("素材 id 重複")
    LIB_DIR.mkdir(parents=True, exist_ok=True)
    (LIB_DIR / "library.json").write_text(json.dumps({"version": 1, "sampleRate": SR, "musicRefLufs": MUSIC_REF_LUFS, "items": items}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"library.json：{len(items)} 項")
    return cmd_verify(a)


def main() -> int:
    ap = argparse.ArgumentParser(description="音訊素材庫")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("list"); s.add_argument("--kind", choices=["music", "sfx", "ambience"]); s.add_argument("--mood"); s.add_argument("--json", action="store_true")
    s = sub.add_parser("analyze"); s.add_argument("file"); s.add_argument("--json", action="store_true")
    s = sub.add_parser("import"); s.add_argument("file"); s.add_argument("--mood"); s.add_argument("--license-type"); s.add_argument("--author")
    s.add_argument("--source-url"); s.add_argument("--proof"); s.add_argument("--title"); s.add_argument("--kind", choices=["music", "sfx", "ambience"])
    s.add_argument("--id"); s.add_argument("--category"); s.add_argument("--onset-ms", type=float); s.add_argument("--energy", type=float, default=0.5)
    s = sub.add_parser("remove"); s.add_argument("id")
    sub.add_parser("verify")
    s = sub.add_parser("licenses"); s.add_argument("--md")
    sub.add_parser("build")
    a = ap.parse_args()
    try:
        return {"list": cmd_list, "analyze": cmd_analyze, "import": cmd_import, "remove": cmd_remove, "verify": cmd_verify,
                "licenses": cmd_licenses, "build": cmd_build}[a.cmd](a)
    except AudioError as e:
        print(f"[錯誤] {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
