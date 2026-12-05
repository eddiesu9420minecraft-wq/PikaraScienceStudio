#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Pikara Science — 3D 模型自動品質檢查（只用標準函式庫，自行解析 GLB 的 JSON 與 BIN chunk）。

  py -3.11 scripts/model_qa.py [--only cpu gpu_card] [--manifest PATH] [--out DIR]

輸出 out/qa/models.json 與 out/qa/models.md；只要有任何 FAIL，結束碼為 1。

檢查項目
  檔案     GLB 可解析、manifest 列出的零件節點存在
  材質     每個 primitive 都有材質、貼圖／影像索引有效、有用貼圖就要有 NORMAL 與對應的 TEXCOORD
  比例     整體外框（最大邊 ≈ 1、底面 ≈ y 0；角色則是身高 ≈ 1）、零件外框退化／NaN／超出模型、與 realSizeMm 的長寬比
  穿插     以實際頂點（含大三角形取樣）對另一零件的「柱狀外殼」做穿透測試：組裝狀態允許 manifest 的 allowOverlap，
           爆炸狀態（explode × 1）不允許任何穿插
  粗糙模型 硬體模型的網格數、三角面數、貼圖數低於門檻視為「基本形狀拼湊」→ FAIL
  動畫     manifest 列出的 clip 存在且長度 > 0；morph target 名稱存在
  授權     license 區塊完整（original / cc0 / cc-by / commercial-ok / user）
  產生器   腳本雜湊與 manifest 相符（不符 → WARN：模型可能過期）
  LOD      檔案存在、零件名稱相同、三角面數較少
"""
import argparse
import hashlib
import json
import math
import os
import struct
import sys
import time

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
MODELS_DIR = os.path.join(ROOT, "public", "assets", "models")
LICENSE_TYPES = {"original", "cc0", "cc-by", "commercial-ok", "user"}
COMP = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}
FMT = {5120: "b", 5121: "B", 5122: "h", 5123: "H", 5125: "I", 5126: "f"}

# 門檻
MIN_TRIS = {"hardware": 8000, "retro": 8000, "character": 5000}
MIN_MESHES = {"hardware": 6, "retro": 5, "character": 8}
MIN_IMAGES = {"hardware": 3, "retro": 3, "character": 2}
MAX_TRIS = {"hardware": 450000, "retro": 450000, "character": 80000}
MAX_BYTES = 13 * 1024 * 1024
CONTACT_TOL = 0.004          # 模型單位：小於此深度視為接觸
MIN_INSIDE = 8


class Glb:
    def __init__(self, path):
        with open(path, "rb") as f:
            d = f.read()
        magic, ver, total = struct.unpack_from("<4sII", d, 0)
        if magic != b"glTF":
            raise ValueError("不是 GLB 檔")
        off = 12
        self.json = None
        self.bin = b""
        while off < len(d):
            ln, typ = struct.unpack_from("<I4s", d, off)
            chunk = d[off + 8: off + 8 + ln]
            if typ == b"JSON":
                self.json = json.loads(chunk.decode("utf-8"))
            elif typ.startswith(b"BIN"):
                self.bin = chunk
            off += 8 + ln + ((4 - ln % 4) % 4 if False else 0)
        self.size = len(d)
        g = self.json
        self.nodes = g.get("nodes", [])
        self.meshes = g.get("meshes", [])
        self.acc = g.get("accessors", [])
        self.views = g.get("bufferViews", [])
        self.materials = g.get("materials", [])
        self._cache = {}
        self.parent = {}
        for i, n in enumerate(self.nodes):
            for c in n.get("children", []):
                self.parent[c] = i
        self.world = {}
        roots = []
        for s in g.get("scenes", []):
            roots += s.get("nodes", [])
        for r in roots:
            self._walk(r, IDENT)

    def _walk(self, i, pm):
        m = mat_mul(pm, node_matrix(self.nodes[i]))
        self.world[i] = m
        for c in self.nodes[i].get("children", []):
            self._walk(c, m)

    def read(self, ai):
        if ai in self._cache:
            return self._cache[ai]
        a = self.acc[ai]
        n = COMP[a["type"]]
        fmt = FMT[a["componentType"]]
        cnt = a["count"]
        if "bufferView" not in a:
            out = [0.0] * (cnt * n)
        else:
            v = self.views[a["bufferView"]]
            base = v.get("byteOffset", 0) + a.get("byteOffset", 0)
            sz = struct.calcsize(fmt) * n
            stride = v.get("byteStride", sz)
            if stride == sz:
                out = list(struct.unpack_from("<%d%s" % (cnt * n, fmt), self.bin, base))
            else:
                out = []
                for k in range(cnt):
                    out += struct.unpack_from("<%d%s" % (n, fmt), self.bin, base + k * stride)
        self._cache[ai] = out
        return out

    def node_by_name(self, name):
        for i, n in enumerate(self.nodes):
            if n.get("name") == name:
                return i
        return None

    def descendants(self, i):
        out = [i]
        for c in self.nodes[i].get("children", []):
            out += self.descendants(c)
        return out

    def mesh_tris(self, mi):
        t = 0
        for p in self.meshes[mi]["primitives"]:
            if p.get("mode", 4) != 4:
                continue
            t += (self.acc[p["indices"]]["count"] if "indices" in p else self.acc[p["attributes"]["POSITION"]]["count"]) // 3
        return t

    def total_tris(self):
        return sum(self.mesh_tris(n["mesh"]) for n in self.nodes if "mesh" in n)


IDENT = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]     # row-major 4x4


def mat_mul(a, b):
    return [sum(a[r * 4 + k] * b[k * 4 + c] for k in range(4)) for r in range(4) for c in range(4)]


def node_matrix(n):
    if "matrix" in n:
        m = n["matrix"]      # column-major
        return [m[c * 4 + r] for r in range(4) for c in range(4)]
    t = n.get("translation", [0, 0, 0]); q = n.get("rotation", [0, 0, 0, 1]); s = n.get("scale", [1, 1, 1])
    x, y, z, w = q
    r = [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w),
         2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w),
         2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]
    return [r[0] * s[0], r[1] * s[1], r[2] * s[2], t[0],
            r[3] * s[0], r[4] * s[1], r[5] * s[2], t[1],
            r[6] * s[0], r[7] * s[1], r[8] * s[2], t[2],
            0, 0, 0, 1]


def xform(m, pts):
    a, b, c, d, e, f, g, h, i, j, k, l = m[:12]
    return [(a * x + b * y + c * z + d, e * x + f * y + g * z + h, i * x + j * y + k * z + l) for (x, y, z) in pts]


def aabb(pts):
    xs = [p[0] for p in pts]; ys = [p[1] for p in pts]; zs = [p[2] for p in pts]
    return [min(xs), min(ys), min(zs)], [max(xs), max(ys), max(zs)]


class Leaf:
    """One mesh node in world space: vertices, extra samples of big triangles, AABB and a lazy column hull."""

    def __init__(self, name, pts, tris):
        self.name = name
        self.pts = pts
        self.tris = tris
        self.lo, self.hi = aabb(pts)
        self._hull = None

    def moved(self, off):
        if not any(off):
            return self
        l = Leaf(self.name, [(x + off[0], y + off[1], z + off[2]) for (x, y, z) in self.pts], self.tris)
        return l

    def hull(self):
        """dict (ix, iz) -> [ymin, ymax] built from vertices plus samples on large triangles."""
        if self._hull is not None:
            return self._hull
        ext = max(self.hi[0] - self.lo[0], self.hi[2] - self.lo[2], 1e-6)
        cell = max(ext / 48.0, 0.0015)
        ox, oz = self.lo[0], self.lo[2]
        H = {}

        def put(x, y, z):
            k = (int((x - ox) / cell), int((z - oz) / cell))
            e = H.get(k)
            if e is None:
                H[k] = [y, y]
            else:
                if y < e[0]:
                    e[0] = y
                if y > e[1]:
                    e[1] = y
        P = self.pts
        for (x, y, z) in P:
            put(x, y, z)
        T = self.tris
        for t in range(0, len(T), 3):
            a, b, c = P[T[t]], P[T[t + 1]], P[T[t + 2]]
            ex = max(a[0], b[0], c[0]) - min(a[0], b[0], c[0])
            ez = max(a[2], b[2], c[2]) - min(a[2], b[2], c[2])
            n = int(max(ex, ez) / cell) + 1
            if n <= 1:
                continue
            n = min(n, 64)
            for i in range(n + 1):
                for j in range(n + 1 - i):
                    u = i / n; v = j / n; w = 1 - u - v
                    put(a[0] * u + b[0] * v + c[0] * w, a[1] * u + b[1] * v + c[1] * w, a[2] * u + b[2] * v + c[2] * w)
        self._hull = (H, cell, ox, oz)
        return self._hull


def inside_count(a, b, tol):
    """Number of a's vertices lying deeper than tol inside b's column hull."""
    lo = [max(a.lo[i], b.lo[i]) for i in range(3)]
    hi = [min(a.hi[i], b.hi[i]) for i in range(3)]
    if any(hi[i] - lo[i] <= tol for i in range(3)):
        return 0, 0.0
    H, cell, ox, oz = b.hull()
    cnt = 0
    deepest = 0.0
    x0, x1, y0, y1, z0, z1 = lo[0], hi[0], lo[1], hi[1], lo[2], hi[2]
    for (x, y, z) in a.pts:
        if x < x0 or x > x1 or y < y0 or y > y1 or z < z0 or z > z1:
            continue
        e = H.get((int((x - ox) / cell), int((z - oz) / cell)))
        if e is None:
            continue
        d = min(y - e[0], e[1] - y, x - b.lo[0], b.hi[0] - x, z - b.lo[2], b.hi[2] - z)
        if d > tol:
            cnt += 1
            if d > deepest:
                deepest = d
    return cnt, deepest


def part_leaves(g, name, cache):
    ni = g.node_by_name(name)
    if ni is None:
        return None
    leaves = []
    for d in g.descendants(ni):
        n = g.nodes[d]
        if "mesh" not in n or d not in g.world:
            continue
        mi = n["mesh"]
        if mi not in cache:
            pts = []; tris = []
            for p in g.meshes[mi]["primitives"]:
                if p.get("mode", 4) != 4 or "POSITION" not in p["attributes"]:
                    continue
                base = len(pts)
                raw = g.read(p["attributes"]["POSITION"])
                pts += [(raw[i], raw[i + 1], raw[i + 2]) for i in range(0, len(raw), 3)]
                if "indices" in p:
                    tris += [base + i for i in g.read(p["indices"])]
                else:
                    tris += list(range(base, len(pts)))
            cache[mi] = (pts, tris)
        pts, tris = cache[mi]
        if pts:
            leaves.append(Leaf(n.get("name", "?"), xform(g.world[d], pts), tris))
    return leaves


def sha256_lf(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        h.update(f.read().replace(b"\r\n", b"\n"))
    return h.hexdigest()


def check_license(lic):
    if not isinstance(lic, dict):
        return "缺少 license 區塊"
    t = lic.get("type")
    if t not in LICENSE_TYPES:
        return "license.type 無效：%r" % (t,)
    need = ["author", "proof"] + (["source"] if t == "original" else ["url"])
    miss = [k for k in need if not str(lic.get(k, "")).strip()]
    if miss:
        return "license 缺少欄位：" + ", ".join(miss)
    return None


class Report:
    def __init__(self, mid):
        self.id = mid
        self.items = []

    def add(self, level, check, msg):
        self.items.append({"level": level, "check": check, "message": msg})

    def ok(self, c, m): self.add("PASS", c, m)
    def warn(self, c, m): self.add("WARN", c, m)
    def fail(self, c, m): self.add("FAIL", c, m)

    @property
    def status(self):
        lv = [i["level"] for i in self.items]
        return "FAIL" if "FAIL" in lv else ("WARN" if "WARN" in lv else "PASS")


def check_materials(g, R):
    bad = 0; notex = 0
    imgs = g.json.get("images", []); texs = g.json.get("textures", [])
    for mi, m in enumerate(g.meshes):
        for pi, p in enumerate(m["primitives"]):
            if "material" not in p or p["material"] >= len(g.materials):
                R.fail("材質", "網格 %s 的 primitive %d 沒有材質" % (m.get("name"), pi)); bad += 1
                continue
            mat = g.materials[p["material"]]
            pbr = mat.get("pbrMetallicRoughness", {})
            refs = [pbr.get("baseColorTexture"), pbr.get("metallicRoughnessTexture"), mat.get("normalTexture"), mat.get("occlusionTexture"), mat.get("emissiveTexture")]
            refs = [r for r in refs if r]
            if "NORMAL" not in p["attributes"]:
                R.fail("材質", "網格 %s 缺少 NORMAL" % m.get("name")); bad += 1
            for r in refs:
                ti = r.get("index", -1)
                if ti < 0 or ti >= len(texs) or texs[ti].get("source", -1) >= len(imgs) or texs[ti].get("source", -1) < 0:
                    R.fail("材質", "材質 %s 參照不存在的貼圖 (index %s)" % (mat.get("name"), ti)); bad += 1
                    continue
                im = imgs[texs[ti]["source"]]
                if "bufferView" not in im and not im.get("uri"):
                    R.fail("材質", "材質 %s 的影像 %s 沒有資料" % (mat.get("name"), im.get("name"))); bad += 1
                tc = r.get("texCoord", 0)
                if tc < 0 or ("TEXCOORD_%d" % tc) not in p["attributes"]:
                    R.fail("材質", "網格 %s 使用貼圖材質 %s 但缺少 TEXCOORD_%d" % (m.get("name"), mat.get("name"), tc)); bad += 1
            if not refs:
                notex += 1
    if not bad:
        R.ok("材質", "所有 primitive 皆有材質；貼圖、影像、法線與 UV 完整（%d 個材質、%d 張影像）" % (len(g.materials), len(imgs)))


def qa_model(mid, e, hdri=False):
    R = Report(mid)
    cat = e.get("category", "hardware")
    path = os.path.join(MODELS_DIR, e.get("file", mid + ".glb"))
    err = check_license(e.get("license"))
    if err:
        R.fail("授權", err)
    else:
        R.ok("授權", "%s／%s" % (e["license"]["type"], e["license"].get("spdx", "—")))
    if not os.path.exists(path):
        R.fail("檔案", "找不到 %s" % e.get("file"))
        return R, {}
    try:
        g = Glb(path)
    except Exception as ex:
        R.fail("檔案", "GLB 解析失敗：%s" % ex)
        return R, {}
    tris = g.total_tris()
    R.ok("檔案", "可解析；%d 節點、%d 網格、%d 三角面、%.2f MB" % (len(g.nodes), len(g.meshes), tris, g.size / 1e6))
    if g.size > MAX_BYTES:
        R.warn("檔案", "檔案 %.1f MB 超過建議上限 12 MB" % (g.size / 1e6))
    if e.get("tris") not in (None, tris):
        R.warn("檔案", "manifest 的 tris (%s) 與實際 (%d) 不符" % (e.get("tris"), tris))

    # generator hash
    gen = e.get("generator") or {}
    sp = os.path.join(ROOT, gen.get("script", ""))
    if gen.get("script") and os.path.exists(sp):
        if gen.get("scriptSha256") and sha256_lf(sp) != gen["scriptSha256"]:
            R.warn("產生器", "腳本 %s 已修改，模型可能過期（請重跑 build_models.py）" % gen["script"])
        else:
            R.ok("產生器", "腳本雜湊相符")
    elif e.get("license", {}).get("type") == "original":
        R.warn("產生器", "找不到產生器腳本 %r" % gen.get("script"))

    check_materials(g, R)

    # primitive-assembly detector
    n_img = len(g.json.get("images", []))
    used_meshes = len({n["mesh"] for n in g.nodes if "mesh" in n})
    probs = []
    if tris < MIN_TRIS.get(cat, 8000):
        probs.append("三角面只有 %d（門檻 %d）" % (tris, MIN_TRIS.get(cat, 8000)))
    if used_meshes < MIN_MESHES.get(cat, 6):
        probs.append("不同網格只有 %d 個（門檻 %d）" % (used_meshes, MIN_MESHES.get(cat, 6)))
    if n_img < MIN_IMAGES.get(cat, 3):
        probs.append("貼圖只有 %d 張（門檻 %d）" % (n_img, MIN_IMAGES.get(cat, 3)))
    if probs:
        R.fail("粗糙模型", "疑似基本形狀拼湊：" + "；".join(probs))
    else:
        R.ok("粗糙模型", "%d 個網格、%d 三角面、%d 張貼圖" % (used_meshes, tris, n_img))
    if tris > MAX_TRIS.get(cat, 450000):
        R.warn("粗糙模型", "三角面 %d 高於建議上限 %d" % (tris, MAX_TRIS.get(cat, 450000)))

    # parts
    cache = {}
    parts = e.get("parts", [])
    leaves = {}
    missing = []
    for p in parts:
        lv = part_leaves(g, p["name"], cache)
        if lv is None:
            missing.append(p["name"])
        else:
            leaves[p["name"]] = lv
            ni = g.node_by_name(p["name"])
            ex = (g.nodes[ni].get("extras") or {})
            if cat != "character" and "explode" not in ex:
                R.warn("零件", "節點 %s 沒有 extras.explode" % p["name"])
    if missing:
        R.fail("零件", "GLB 缺少節點：" + ", ".join(missing))
    else:
        R.ok("零件", "%d 個零件節點皆存在" % len(parts))

    # bounds / scale
    allp = [pt for p in parts if not p.get("micro") for lf in leaves.get(p["name"], []) for pt in (lf.lo, lf.hi)]
    if allp:
        lo, hi = aabb(allp)
        dims = [hi[i] - lo[i] for i in range(3)]
        if any(math.isnan(v) or math.isinf(v) for v in lo + hi):
            R.fail("比例", "外框含 NaN／Inf")
        elif cat == "character":
            if abs(dims[1] - 1.0) > 0.03 or abs(lo[1]) > 0.01:
                R.fail("比例", "角色身高 %.3f、腳底 y=%.3f（應為 1.0 與 0）" % (dims[1], lo[1]))
            else:
                R.ok("比例", "身高 %.3f、腳底 y=%.3f" % (dims[1], lo[1]))
        else:
            if abs(max(dims) - 1.0) > 0.02 or abs(lo[1]) > 0.01 or abs(lo[0] + hi[0]) > 0.02 or abs(lo[2] + hi[2]) > 0.02:
                R.fail("比例", "外框 %s～%s：最大邊應為 1、置中、底面 y=0" % ([round(v, 3) for v in lo], [round(v, 3) for v in hi]))
            else:
                R.ok("比例", "最大邊 %.3f、底面 y=%.3f、X/Z 置中" % (max(dims), lo[1]))
            real = e.get("realSizeMm")
            if real and all(real):
                k = max(real)
                worst = max(abs(dims[i] - real[i] / k) for i in range(3))
                if worst > 0.03:
                    R.fail("比例", "長寬高比例與 realSizeMm %s 不符（最大偏差 %.3f）" % (real, worst))
                else:
                    R.ok("比例", "與 realSizeMm %s 的比例相符（偏差 %.3f）" % (real, worst))
            else:
                R.warn("比例", "沒有 realSizeMm，無法檢查比例")
        bad = []
        for p in parts:
            for lf in leaves.get(p["name"], []):
                d = [lf.hi[i] - lf.lo[i] for i in range(3)]
                if any(math.isnan(v) for v in d) or sorted(d)[1] < 1e-7:
                    bad.append("%s/%s 退化" % (p["name"], lf.name))
                elif not p.get("micro") and cat != "character":
                    if any(lf.lo[i] < lo[i] - 0.02 or lf.hi[i] > hi[i] + 0.02 for i in range(3)):
                        bad.append("%s/%s 超出模型外框" % (p["name"], lf.name))
        if bad:
            R.fail("比例", "零件外框異常：" + "；".join(bad[:8]))
        else:
            R.ok("比例", "各零件外框正常（無退化、無 NaN、未超出模型）")

    # interpenetration
    if cat != "character" and len(parts) > 1:
        allow = {frozenset(p) for p in e.get("allowOverlap", [])}
        solid = [p for p in parts if not p.get("micro") and p["name"] in leaves]
        for state, scale in (("組裝", 0.0), ("爆炸", 1.0)):
            L = {}
            for p in solid:
                off = [v * scale for v in p.get("explode", [0, 0, 0])]
                L[p["name"]] = [lf.moved(off) for lf in leaves[p["name"]]]
            found = []; allowed_hits = 0
            for i in range(len(solid)):
                for j in range(i + 1, len(solid)):
                    a, b = solid[i]["name"], solid[j]["name"]
                    cnt = 0; deep = 0.0
                    for la in L[a]:
                        for lb in L[b]:
                            if any(min(la.hi[k], lb.hi[k]) - max(la.lo[k], lb.lo[k]) <= CONTACT_TOL for k in range(3)):
                                continue
                            c1, d1 = inside_count(la, lb, CONTACT_TOL)
                            c2, d2 = inside_count(lb, la, CONTACT_TOL)
                            cnt += c1 + c2; deep = max(deep, d1, d2)
                    if cnt >= MIN_INSIDE:
                        if scale == 0.0 and frozenset((a, b)) in allow:
                            allowed_hits += 1
                        else:
                            found.append("%s × %s（%d 個頂點、最深 %.3f）" % (a, b, cnt, deep))
            if found:
                R.fail("穿插", "%s狀態有未宣告的穿插：%s" % (state, "；".join(found[:10])))
            else:
                R.ok("穿插", "%s狀態無未宣告的穿插%s" % (state, "（%d 組為 allowOverlap 宣告的接觸／包覆）" % allowed_hits if scale == 0.0 else ""))

    # animations
    anims = {a.get("name"): a for a in g.json.get("animations", [])}
    bad = []
    for nm in e.get("animations", []):
        a = anims.get(nm)
        if a is None:
            bad.append("%s 不存在" % nm); continue
        dur = 0.0
        for s in a.get("samplers", []):
            mx = g.acc[s["input"]].get("max", [0])[0]
            dur = max(dur, mx)
        if dur <= 0:
            bad.append("%s 長度為 0" % nm)
    if bad:
        R.fail("動畫", "；".join(bad))
    elif e.get("animations"):
        R.ok("動畫", "clip：" + ", ".join("%s" % n for n in e["animations"]))
    if cat == "character":
        need = {"idle", "wave", "talk", "walk", "think", "cheer"}
        miss = need - set(anims)
        if miss:
            R.fail("動畫", "角色缺少 clip：" + ", ".join(sorted(miss)))
        if not g.json.get("skins") or not any("skin" in n for n in g.nodes):
            R.fail("動畫", "角色沒有骨架 (skin)")

    # morphs
    bad = []
    for node_name, names in (e.get("morphs") or {}).items():
        ni = g.node_by_name(node_name)
        if ni is None or "mesh" not in g.nodes[ni]:
            bad.append("%s 節點不存在" % node_name); continue
        m = g.meshes[g.nodes[ni]["mesh"]]
        tn = (m.get("extras") or {}).get("targetNames", [])
        miss = [n for n in names if n not in tn]
        if miss:
            bad.append("%s 缺少 %s" % (node_name, ",".join(miss)))
        if any(len(p.get("targets", [])) != len(tn) for p in m["primitives"]):
            bad.append("%s 的 targets 數量與名稱不符" % node_name)
    if cat == "character":
        mm = e.get("morphs") or {}
        if set(mm.get("mouth", [])) < {"open", "smile", "frown", "o"}:
            bad.append("mouth 需有 open/smile/frown/o")
        if not any("blink" in v for v in mm.values()):
            bad.append("缺少 blink")
    if bad:
        R.fail("表情", "；".join(bad))
    elif e.get("morphs"):
        R.ok("表情", "；".join("%s: %s" % (k, "/".join(v)) for k, v in e["morphs"].items()))

    # LOD
    for lod in e.get("lods", []):
        lp = os.path.join(MODELS_DIR, lod.get("file", ""))
        if not os.path.exists(lp):
            R.fail("LOD", "找不到 %s" % lod.get("file")); continue
        try:
            gl = Glb(lp)
        except Exception as ex:
            R.fail("LOD", "%s 解析失敗：%s" % (lod.get("file"), ex)); continue
        miss = [p["name"] for p in parts if gl.node_by_name(p["name"]) is None]
        lt = gl.total_tris()
        if cat == "character" and (not gl.json.get("skins") or not any("skin" in n for n in gl.nodes)):
            R.fail("LOD", "%s 遺失骨架蒙皮 (skin)" % lod["file"])
        elif miss:
            R.fail("LOD", "%s 缺少節點：%s" % (lod["file"], ", ".join(miss)))
        elif lt >= tris:
            R.fail("LOD", "%s 的三角面 (%d) 沒有少於 LOD0 (%d)" % (lod["file"], lt, tris))
        else:
            R.ok("LOD", "%s：%d 三角面（LOD0 的 %.0f%%）、%.2f MB" % (lod["file"], lt, 100.0 * lt / tris, gl.size / 1e6))
            if lt > tris * 0.6:
                R.warn("LOD", "%s 只減到 %.0f%%（目標 25–35%%）" % (lod["file"], 100.0 * lt / tris))
    if not e.get("lods"):
        R.warn("LOD", "沒有 LOD 檔")

    # thumbnails
    miss = [v for v in (e.get("thumbnails") or {}).values() if not os.path.exists(os.path.join(MODELS_DIR, v))]
    if miss:
        R.fail("縮圖", "找不到：" + ", ".join(miss))
    elif e.get("thumbnails"):
        R.ok("縮圖", ", ".join(sorted(e["thumbnails"])))
    else:
        R.warn("縮圖", "沒有縮圖")
    stats = {"tris": tris, "sizeBytes": g.size, "meshes": used_meshes, "images": n_img,
             "lodTris": [l.get("tris") for l in e.get("lods", [])]}
    return R, stats


def qa_hdri(name, e):
    R = Report("hdri:" + name)
    err = check_license(e.get("license"))
    if err:
        R.fail("授權", err)
    else:
        R.ok("授權", e["license"]["type"])
    p = os.path.normpath(os.path.join(MODELS_DIR, e.get("file", "")))
    if not os.path.exists(p):
        R.fail("檔案", "找不到 %s" % e.get("file"))
        return R, {}
    with open(p, "rb") as f:
        head = f.read(200)
    if not head.startswith(b"#?RADIANCE") or b"32-bit_rle_rgbe" not in head:
        R.fail("檔案", "不是 Radiance RGBE (.hdr)")
    else:
        dims = head.split(b"\n\n", 1)[1].split(b"\n")[0].decode("ascii", "replace") if b"\n\n" in head else "?"
        R.ok("檔案", "Radiance RGBE，%s，%.2f MB" % (dims, os.path.getsize(p) / 1e6))
    return R, {"sizeBytes": os.path.getsize(p)}


def main():
    ap = argparse.ArgumentParser(description="Pikara 3D 模型品質檢查")
    ap.add_argument("--only", nargs="*", help="只檢查指定模型 id")
    ap.add_argument("--manifest", default=os.path.join(MODELS_DIR, "manifest.json"))
    ap.add_argument("--out", default=os.path.join(ROOT, "out", "qa"))
    a = ap.parse_args()
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    if not os.path.exists(a.manifest):
        print("[model_qa] 找不到 manifest：%s" % a.manifest)
        return 1
    with open(a.manifest, "r", encoding="utf-8") as f:
        man = json.load(f)
    t0 = time.time()
    reports = []
    for mid, e in man.get("models", {}).items():
        if a.only and mid not in a.only:
            continue
        R, st = qa_model(mid, e)
        reports.append((R, st, e))
        print("[model_qa] %-12s %s" % (mid, R.status))
        for it in R.items:
            if it["level"] != "PASS":
                print("    %s %s：%s" % (it["level"], it["check"], it["message"]))
    if not a.only:
        for name, e in man.get("hdri", {}).items():
            R, st = qa_hdri(name, e)
            reports.append((R, st, e))
            print("[model_qa] %-12s %s" % ("hdri:" + name, R.status))
            for it in R.items:
                if it["level"] != "PASS":
                    print("    %s %s：%s" % (it["level"], it["check"], it["message"]))
    os.makedirs(a.out, exist_ok=True)
    overall = "FAIL" if any(r.status == "FAIL" for r, _, _ in reports) else ("WARN" if any(r.status == "WARN" for r, _, _ in reports) else "PASS")
    js = {"generated": time.strftime("%Y-%m-%d %H:%M:%S"), "status": overall,
          "models": {r.id: {"status": r.status, "stats": st, "checks": r.items} for r, st, _ in reports}}
    with open(os.path.join(a.out, "models.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump(js, f, ensure_ascii=False, indent=1)
    md = ["# 3D 模型品質檢查報告", "", "- 產生時間：%s" % js["generated"], "- 整體結果：**%s**" % overall, "",
          "| 模型 | 結果 | 三角面 (LOD0 / LOD1) | 檔案大小 | 網格 | 貼圖 | FAIL | WARN |", "|---|---|---|---|---|---|---|---|"]
    for r, st, e in reports:
        nf = sum(1 for i in r.items if i["level"] == "FAIL"); nw = sum(1 for i in r.items if i["level"] == "WARN")
        lt = "/".join(str(x) for x in st.get("lodTris", [])) or "—"
        md.append("| %s | %s | %s / %s | %s | %s | %s | %d | %d |" % (
            r.id, r.status, st.get("tris", "—"), lt, ("%.2f MB" % (st["sizeBytes"] / 1e6)) if st.get("sizeBytes") else "—",
            st.get("meshes", "—"), st.get("images", "—"), nf, nw))
    for r, st, e in reports:
        md += ["", "## %s — %s" % (r.id, r.status), ""]
        for it in r.items:
            md.append("- **%s** %s：%s" % (it["level"], it["check"], it["message"]))
    with open(os.path.join(a.out, "models.md"), "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(md) + "\n")
    print("[model_qa] 整體：%s（%.1f 秒）→ %s" % (overall, time.time() - t0, os.path.join(a.out, "models.md")))
    return 1 if overall == "FAIL" else 0


if __name__ == "__main__":
    sys.exit(main())
