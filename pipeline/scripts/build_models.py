#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Pikara Science — 3D 模型建置驅動程式（只用標準函式庫）。

  py -3.11 scripts/build_models.py [--only cpu gpu_card] [--force] [--blender PATH] [--list] [--no-qa]

以 Blender 無介面模式逐一執行 assets3d/blender/build_<id>.py，產生
public/assets/models/<id>.glb、<id>.lod1.glb、縮圖與 manifest.json，最後執行 scripts/model_qa.py。
腳本雜湊與輸出檔都沒變的模型會略過（--force 強制重建）。
Blender 搜尋順序：--blender、環境變數 PIKARA_BLENDER、PATH、各平台預設安裝路徑。
"""
import argparse
import glob
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
GEN_DIR = os.path.join(ROOT, "assets3d", "blender")
MODELS_DIR = os.path.join(ROOT, "public", "assets", "models")
HDRI_DIR = os.path.join(ROOT, "public", "assets", "hdri")
MANIFEST = os.path.join(MODELS_DIR, "manifest.json")
LOG_DIR = os.path.join(ROOT, "out", "models_work", "logs")
COMMON = ("pk_common.py", "pk_parts.py", "pk_anim.py", "pk_char.py")
# hdri first: thumbnails are lit with it
ORDER = ["hdri", "cpu", "ram_dimm", "gpu_card", "motherboard", "retro_pc", "char_cpu", "char_gpu", "char_ram"]


def sha_lf(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        h.update(f.read().replace(b"\r\n", b"\n"))
    return h.hexdigest()


def common_sha():
    h = hashlib.sha256()
    for fn in COMMON:
        with open(os.path.join(GEN_DIR, fn), "rb") as f:
            h.update(f.read().replace(b"\r\n", b"\n"))
    return h.hexdigest()


def find_blender(arg=None):
    cands = []
    if arg:
        cands.append(arg)
    if os.environ.get("PIKARA_BLENDER"):
        cands.append(os.environ["PIKARA_BLENDER"])
    w = shutil.which("blender")
    if w:
        cands.append(w)
    if sys.platform == "win32":
        for base in (os.environ.get("ProgramFiles", r"C:\Program Files"), os.environ.get("ProgramFiles(x86)", ""), os.environ.get("LOCALAPPDATA", "")):
            if base:
                cands += sorted(glob.glob(os.path.join(base, "Blender Foundation", "Blender*", "blender.exe")), reverse=True)
    elif sys.platform == "darwin":
        cands += ["/Applications/Blender.app/Contents/MacOS/Blender", os.path.expanduser("~/Applications/Blender.app/Contents/MacOS/Blender")]
    else:
        cands += ["/usr/bin/blender", "/usr/local/bin/blender", "/snap/bin/blender", "/opt/blender/blender"] + \
                 sorted(glob.glob(os.path.expanduser("~/blender*/blender")), reverse=True)
    for c in cands:
        if c and os.path.isfile(c):
            return c
    return None


def available():
    ids = [os.path.basename(p)[6:-3] for p in glob.glob(os.path.join(GEN_DIR, "build_*.py"))]
    return [i for i in ORDER if i in ids] + sorted(i for i in ids if i not in ORDER)


def load_manifest():
    try:
        with open(MANIFEST, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {"models": {}, "hdri": {}}


def up_to_date(mid, man, csha):
    script = os.path.join(GEN_DIR, "build_%s.py" % mid)
    if mid == "hdri":
        ents = man.get("hdri", {})
        if not ents:
            return False
        for e in ents.values():
            if (e.get("generator") or {}).get("scriptSha256") != sha_lf(script):
                return False
            if not os.path.exists(os.path.normpath(os.path.join(MODELS_DIR, e.get("file", "")))):
                return False
        return True
    e = man.get("models", {}).get(mid)
    if not e:
        return False
    g = e.get("generator") or {}
    if g.get("scriptSha256") != sha_lf(script) or g.get("commonSha256") != csha:
        return False
    files = [e.get("file")] + [l.get("file") for l in e.get("lods", [])] + list((e.get("thumbnails") or {}).values())
    return all(f and os.path.exists(os.path.join(MODELS_DIR, f)) for f in files)


def main():
    ap = argparse.ArgumentParser(description="建置 Pikara 3D 模型資產")
    ap.add_argument("--only", nargs="*", help="只建置指定 id（例：cpu gpu_card hdri）")
    ap.add_argument("--force", action="store_true", help="即使沒有變更也重建")
    ap.add_argument("--blender", help="blender 執行檔路徑")
    ap.add_argument("--list", action="store_true", help="列出可建置的項目與狀態後結束")
    ap.add_argument("--no-qa", action="store_true", help="建置後不執行 model_qa.py")
    a = ap.parse_args()
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    ids = available()
    man = load_manifest()
    csha = common_sha()
    if a.list:
        for i in ids:
            st = "最新" if up_to_date(i, man, csha) else "需要建置"
            e = man.get("models", {}).get(i, {})
            extra = "  %d tris, %.1f MB" % (e.get("tris", 0), e.get("sizeBytes", 0) / 1e6) if e else ""
            print("[models] %-12s %s%s" % (i, st, extra))
        return 0
    want = ids
    if a.only:
        bad = [i for i in a.only if i not in ids]
        if bad:
            print("[models] 未知的模型 id：%s（可用：%s）" % (", ".join(bad), ", ".join(ids)))
            return 2
        want = [i for i in ids if i in a.only]
    todo = [i for i in want if a.force or not up_to_date(i, man, csha)]
    for i in want:
        if i not in todo:
            print("[models] %s … 略過（腳本與輸出皆未變更）" % i)
    failed = []
    if todo:
        blender = find_blender(a.blender)
        if not blender:
            print("[models] 錯誤：找不到 Blender。請安裝 Blender 5.x（https://www.blender.org/download/），"
                  "或用 --blender <路徑>／環境變數 PIKARA_BLENDER 指定 blender 執行檔。")
            return 3
        os.makedirs(LOG_DIR, exist_ok=True)
        print("[models] 使用 Blender：%s" % blender)
        for i in todo:
            t = time.time()
            sys.stdout.write("[models] %s … " % i); sys.stdout.flush()
            log = os.path.join(LOG_DIR, i + ".log")
            env = dict(os.environ)
            env.pop("PK_FAST", None)
            with open(log, "w", encoding="utf-8", errors="replace") as lf:
                p = subprocess.run([blender, "-b", "--factory-startup", "--python", os.path.join(GEN_DIR, "build_%s.py" % i)],
                                   stdout=lf, stderr=subprocess.STDOUT, cwd=ROOT, env=env)
            res = None
            with open(log, "r", encoding="utf-8", errors="replace") as lf:
                for line in lf:
                    if line.startswith("PK_RESULT "):
                        try:
                            res = json.loads(line[10:])
                        except Exception:
                            pass
            dt = time.time() - t
            if res is None:
                failed.append(i)
                print("失敗（結束碼 %s，%.0f s）→ 詳見 %s" % (p.returncode, dt, log))
            elif i == "hdri":
                print("ok (%.1f MB, %.0f s)" % (res.get("bytes", 0) / 1e6, dt))
            else:
                print("ok (%d tris, LOD1 %d tris, %.1f MB, %.0f s)" % (res.get("tris", 0), res.get("lod1", 0), res.get("bytes", 0) / 1e6, dt))
    if failed:
        print("[models] 建置失敗：%s" % ", ".join(failed))
    rc = 0
    if not a.no_qa:
        cmd = [sys.executable, os.path.join(ROOT, "scripts", "model_qa.py")]
        only = [i for i in (a.only or []) if i != "hdri"]
        if only:
            cmd += ["--only"] + only
        rc = subprocess.run(cmd, cwd=ROOT).returncode
    return 1 if failed else rc


if __name__ == "__main__":
    sys.exit(main())
