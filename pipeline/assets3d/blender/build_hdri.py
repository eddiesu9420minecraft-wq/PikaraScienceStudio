# -*- coding: utf-8 -*-
"""Original procedural studio HDRIs (analytic soft-boxes, numpy -> Radiance RGBE with RLE).

  studio_dark_gold.hdr : dark studio, neutral key, warm gold rim, faint cool fill, floor bounce
  studio_neutral.hdr   : brighter neutral tent for material previews

Equirect mapping matches three.js: u = atan2(z, x) / 2pi + 0.5, v = asin(y) / pi + 0.5 (y up).
"""
import os
import sys
import math
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pk_common as pk

W, H = 2048, 1024


def dirs():
    u = (np.arange(W, dtype=np.float64) + 0.5) / W
    v = 1.0 - (np.arange(H, dtype=np.float64) + 0.5) / H
    phi = (u - 0.5) * 2 * math.pi
    th = (v - 0.5) * math.pi
    cy = np.cos(th)[:, None]
    x = cy * np.cos(phi)[None, :]
    z = cy * np.sin(phi)[None, :]
    y = np.broadcast_to(np.sin(th)[:, None], (H, W))
    return x, y, z


def smooth(e0, e1, x):
    t = np.clip((x - e0) / (e1 - e0), 0, 1)
    return t * t * (3 - 2 * t)


def softbox(D, az, el, wdeg, hdeg, color, intensity, soft=0.25, grad=0.25):
    """Rectangular emitter centred at (az, el) degrees, angular size wdeg x hdeg, soft edges."""
    x, y, z = D
    a, e = math.radians(az), math.radians(el)
    c = np.array([math.cos(e) * math.cos(a), math.sin(e), math.cos(e) * math.sin(a)])
    up = np.array([0.0, 1.0, 0.0])
    if abs(c[1]) > 0.98:
        up = np.array([1.0, 0.0, 0.0])
    t = np.cross(up, c); t /= np.linalg.norm(t)
    b = np.cross(c, t)
    dc = x * c[0] + y * c[1] + z * c[2]
    ok = dc > 0.05
    dcs = np.where(ok, dc, 1.0)
    px = (x * t[0] + y * t[1] + z * t[2]) / dcs
    py = (x * b[0] + y * b[1] + z * b[2]) / dcs
    hw, hh = math.tan(math.radians(wdeg / 2)), math.tan(math.radians(hdeg / 2))
    sw, sh = hw * soft, hh * soft
    m = (1 - smooth(hw - sw, hw + sw, np.abs(px))) * (1 - smooth(hh - sh, hh + sh, np.abs(py)))
    m = np.where(ok, m, 0.0)
    g = 1.0 - grad * np.clip((px / hw) ** 2 + (py / hh) ** 2, 0, 2) * 0.5
    val = m * g * intensity
    return val[:, :, None] * np.asarray(color, np.float64)[None, None, :]


def write_hdr(path, img):
    """float RGB (H, W, 3), row 0 = top -> Radiance RGBE, new-style RLE."""
    img = np.maximum(img, 0.0).astype(np.float64)
    mx = img.max(axis=2)
    e = np.zeros_like(mx, dtype=np.int32)
    nz = mx > 1e-32
    m, ex = np.frexp(np.where(nz, mx, 1.0))
    scale = np.where(nz, 256.0 / np.ldexp(1.0, ex), 0.0)
    rgbe = np.zeros((H, W, 4), np.uint8)
    rgbe[:, :, :3] = np.clip(img * scale[:, :, None], 0, 255).astype(np.uint8)
    rgbe[:, :, 3] = np.where(nz, ex + 128, 0).astype(np.uint8)
    out = bytearray()
    out += b"#?RADIANCE\n# Pikara Science procedural studio HDRI (original work, CC0)\nFORMAT=32-bit_rle_rgbe\n\n"
    out += ("-Y %d +X %d\n" % (H, W)).encode("ascii")
    for r in range(H):
        out += bytes((2, 2, (W >> 8) & 0xFF, W & 0xFF))
        for ch in range(4):
            line = rgbe[r, :, ch]
            # run boundaries
            chg = np.flatnonzero(line[1:] != line[:-1]) + 1
            starts = np.concatenate(([0], chg))
            lens = np.diff(np.concatenate((starts, [W])))
            lit = bytearray()

            def flush():
                i = 0
                while i < len(lit):
                    n = min(128, len(lit) - i)
                    out.append(n); out.extend(lit[i:i + n]); i += n
                lit.clear()
            if len(starts) > W * 0.6:
                lit.extend(line.tobytes()); flush(); continue
            for s, n in zip(starts.tolist(), lens.tolist()):
                v = int(line[s])
                if n >= 4:
                    flush()
                    while n > 0:
                        k = min(127, n)
                        if k < 3:
                            lit.extend(bytes([v]) * k)
                        else:
                            out.append(128 + k); out.append(v)
                        n -= k
                else:
                    lit.extend(bytes([v]) * n)
            flush()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(out)
    return len(out)


def preview(path, img, exposure=1.0):
    t = 1.0 - np.exp(-img * exposure)
    pk.write_png(path, pk.to8(t[::2, ::2] ** (1 / 2.2)))


def dark_gold():
    D = dirs()
    x, y, z = D
    img = np.zeros((H, W, 3))
    # ambient: very dark blue ceiling -> slightly lighter horizon -> warm dark floor
    hor = np.exp(-(y / 0.22) ** 2)
    img += (0.010 + 0.022 * hor)[:, :, None] * np.array([0.55, 0.68, 1.0])[None, None, :]
    floor = smooth(0.0, -0.5, y)
    img += (floor * 0.050)[:, :, None] * np.array([1.0, 0.80, 0.52])[None, None, :]
    # key: large neutral soft-box, front-right high   (camera looks down -Z; +Z is "front")
    img += softbox(D, 62, 48, 58, 40, (1.0, 0.975, 0.94), 10.0, soft=0.22)
    # warm gold rim: tall strip back-left
    img += softbox(D, 205, 22, 16, 64, (1.0, 0.70, 0.26), 14.0, soft=0.3)
    # thin cool kicker back-right
    img += softbox(D, -40, 30, 10, 50, (0.52, 0.74, 1.0), 6.0, soft=0.35)
    # faint cool fill, front-left, big
    img += softbox(D, 140, 8, 80, 56, (0.60, 0.76, 1.0), 0.7, soft=0.5)
    # overhead strip
    img += softbox(D, 90, 86, 46, 14, (1.0, 0.96, 0.9), 1.8, soft=0.5)
    # subtle gold floor bounce pool below the key
    img += softbox(D, 70, -62, 80, 60, (1.0, 0.74, 0.36), 0.22, soft=0.8)
    return img


def neutral():
    D = dirs()
    x, y, z = D
    img = np.zeros((H, W, 3))
    grad = 0.30 + 0.25 * smooth(-0.3, 0.9, y)
    img += grad[:, :, None] * np.array([0.98, 0.99, 1.0])[None, None, :]
    img += (smooth(0.0, -0.6, y) * 0.10)[:, :, None] * np.array([1.0, 0.98, 0.95])[None, None, :]
    img += softbox(D, 90, 80, 100, 70, (1.0, 1.0, 1.0), 6.0, soft=0.3)
    img += softbox(D, 40, 25, 50, 60, (1.0, 0.99, 0.97), 4.5, soft=0.3)
    img += softbox(D, 150, 25, 50, 60, (0.97, 0.99, 1.0), 3.5, soft=0.3)
    img += softbox(D, 270, 30, 70, 50, (1.0, 1.0, 1.0), 2.0, soft=0.4)
    return img


def main():
    os.makedirs(pk.HDRI_DIR, exist_ok=True)
    os.makedirs(os.path.join(pk.WORK_DIR, "hdri"), exist_ok=True)
    entries = {}
    for name, fn, desc in (("studio_dark_gold", dark_gold, "深色攝影棚：中性主光、金色輪廓光、冷色補光、地面反射"),
                           ("studio_neutral", neutral, "明亮中性攝影棚（材質預覽用）")):
        img = fn()
        p = os.path.join(pk.HDRI_DIR, name + ".hdr")
        n = write_hdr(p, img)
        preview(os.path.join(pk.WORK_DIR, "hdri", name + "_preview.png"), img, 0.6)
        pk.log("hdri", name, "%.2f MB" % (n / 1e6), "max", float(img.max()))
        entries[name] = {"file": "../hdri/%s.hdr" % name, "title_zh": desc, "size": [W, H], "format": "RGBE (Radiance .hdr)",
                         "sizeBytes": n,
                         "generator": {"tool": "numpy (Blender bundled Python)", "script": "assets3d/blender/build_hdri.py",
                                       "scriptSha256": pk.sha256_file(os.path.abspath(__file__))},
                         "license": pk.license_block("assets3d/blender/build_hdri.py")}

    def upd(man):
        man["hdri"].update(entries)
    pk.update_manifest(upd)
    print("PK_RESULT " + __import__("json").dumps({"id": "hdri", "bytes": sum(e["sizeBytes"] for e in entries.values())}))


if __name__ == "__main__":
    main()
