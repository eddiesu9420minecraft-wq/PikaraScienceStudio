# -*- coding: utf-8 -*-
"""cpu — generic desktop LGA processor for teardown shots (original, procedural).

Parts: ihs, tim, die, die_layers (micro), substrate, caps, pads.
Authoring units: millimetres, Z up. Substrate 45 x 37.5 mm.
"""
import os
import sys
import math
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pk_common as pk
import bpy
from mathutils import Vector, Matrix

SEED = 11
SW, SH, ST = 45.0, 37.5, 1.2            # substrate
DW, DH, DT = 11.5, 17.0, 0.78           # die (x, y, thickness)
DIE_Z = ST + 0.05
GAP = 0.12                              # adhesive under the IHS flange
FW, FH = 38.0, 33.5                     # IHS flange footprint
PW, PH = 33.0, 28.6                     # IHS plateau
CAVW, CAVH = 30.0, 25.6                 # IHS cavity
TIM_T = 0.2
MICRO_SCALE = 0.05


# ----------------------------------------------------------------------------- textures
def tex_ihs(rng):
    n = pk.texsize(2048)
    cv = pk.Canvas(n, n, (-17, -17, 17, 17))
    etch = cv.new()
    cv.text(etch, "PIKARA", 0, 7.0, 2.3, bold=True)  # v0.4: was 3.3
    cv.text(etch, "P7  SERIES", 0, 3.3, 1.75)
    cv.text(etch, "PK7-8800X", 0, 0.2, 1.75)
    cv.text(etch, "8C / 16T    5.2GHZ", 0, -2.9, 1.5)
    cv.text(etch, "TW 2611A428  PIKARA SCIENCE", -1.5, -6.2, 1.05)
    cv.text(etch, "X428B771", -6.3, -8.6, 1.05)
    # 2D matrix code (random, not a real symbol)
    cells = 14; cs = 0.36; ox, oy = 9.2, -9.9
    grid = rng.random((cells, cells)) > 0.5
    grid[:, 0] = True; grid[-1, :] = True
    grid[0, ::2] = True; grid[::2, -1] = True
    for i in range(cells):
        for j in range(cells):
            if grid[i, j]:
                cv.rect(etch, ox + j * cs, oy + (cells - 1 - i) * cs, ox + (j + 1) * cs, oy + (cells - i) * cs, 1.0)
    cv.poly(etch, [(-14.6, -11.8), (-12.6, -11.8), (-14.6, -9.8)])
    etch = pk.blur(etch, 0.5)
    # dotted laser texture inside the etch
    dots = (pk.value_noise(n, n, 2, rng, 1) - 0.5)
    brushed_n, brushed_orm = pk.brushed_maps(n, rng, "x", strength=0.55, rough=0.27, rough_var=0.10, streak=300)
    grain = pk.value_noise(n, n, 90, rng, 3)
    height = -etch * 1.6 + etch * dots * 1.5
    nrm_e = pk.normal_from_height(pk.blur(height, 0.6), 2.0)
    # combine normals (whiteout-ish: add xy)
    nrm = brushed_n.copy()
    nrm[:, :, :2] = np.clip(brushed_n[:, :, :2] * (1 - etch[:, :, None] * 0.8) + (nrm_e[:, :, :2] - 0.5), 0, 1)
    base = np.zeros((n, n, 3), np.float32) + np.array([0.80, 0.795, 0.77], np.float32)
    base *= (0.94 + 0.10 * grain)[:, :, None]
    base = pk.comp(base, (0.42, 0.42, 0.41), etch * 0.9)
    rough = brushed_orm[:, :, 1] * (1 - etch) + (0.62 + dots * 0.2) * etch
    orm = np.stack([np.ones_like(rough), np.clip(rough, 0.05, 1), np.ones_like(rough)], axis=2)
    return pk.tex_material("cpu_ihs_nickel", base, nrm, orm, normal_fmt="jpg", color=(0.8, 0.8, 0.78, 1), metal=1.0, rough=0.28)


def _fill(img, cv, x0, y0, x1, y1, col):
    c0, r0 = cv.px(x0, y1); c1, r1 = cv.px(x1, y0)
    c0, c1 = int(round(c0)), int(round(c1)); r0, r1 = int(round(r0)), int(round(r1))
    c0 = max(0, c0); r0 = max(0, r0)
    if c1 > c0 and r1 > r0:
        img[r0:r1, c0:c1] = col
    return r0, r1, c0, c1


def _subdivide(img, hm, cv, rng, x0, y0, x1, y1, col, depth, minsz):
    w, h = x1 - x0, y1 - y0
    if depth == 0 or (w < minsz * 2 and h < minsz * 2):
        c = np.clip(np.array(col) * rng.uniform(0.72, 1.2) + rng.uniform(-0.02, 0.02, 3), 0, 1)
        g = 0.035
        r0, r1, c0, c1 = _fill(img, cv, x0 + g, y0 + g, x1 - g, y1 - g, c)
        if r1 > r0 and c1 > c0:
            style = rng.integers(0, 4)
            pitch = max(2, int(rng.uniform(0.05, 0.11) * cv.sx))
            if style == 0:
                img[r0:r1:pitch, c0:c1] *= 0.72
            elif style == 1:
                img[r0:r1, c0:c1:pitch] *= 0.72
            elif style == 2:
                img[r0:r1:pitch, c0:c1] *= 0.8; img[r0:r1, c0:c1:pitch * 2] *= 0.8
            hm[r0:r1, c0:c1] = rng.uniform(0.3, 1.0)
        return
    if (w > h and w >= minsz * 2) or h < minsz * 2:
        s = x0 + w * rng.uniform(0.35, 0.65)
        _subdivide(img, hm, cv, rng, x0, y0, s, y1, col, depth - 1, minsz)
        _subdivide(img, hm, cv, rng, s, y0, x1, y1, col, depth - 1, minsz)
    else:
        s = y0 + h * rng.uniform(0.35, 0.65)
        _subdivide(img, hm, cv, rng, x0, y0, x1, s, col, depth - 1, minsz)
        _subdivide(img, hm, cv, rng, x0, s, x1, y1, col, depth - 1, minsz)


def tex_die(rng):
    w, h = pk.texsize(1024), pk.texsize(2048)
    cv = pk.Canvas(w, h, (-DW / 2, -DW, DW / 2, DW))        # square pixels: 11.5 x 23 mm
    img = np.zeros((h, w, 3), np.float32) + np.array([0.035, 0.045, 0.07], np.float32)
    hm = np.zeros((h, w), np.float32)
    core = pk.hexrgb("#2F8494"); cache = pk.hexrgb("#B8863A"); gpu = pk.hexrgb("#6B58B0")
    io = pk.hexrgb("#8A4F63"); misc = pk.hexrgb("#3E6E58")
    x0, x1 = -DW / 2 + 0.35, DW / 2 - 0.35
    y0, y1 = -DH / 2 + 0.35, DH / 2 - 0.35
    # IO ring strips left/right
    _subdivide(img, hm, cv, rng, x0, y0, x0 + 0.7, y1, io, 5, 0.25)
    _subdivide(img, hm, cv, rng, x1 - 0.7, y0, x1, y1, io, 5, 0.25)
    xa, xb = x0 + 0.8, x1 - 0.8
    # iGPU block (bottom), system agent (top)
    gy = y0 + 4.3
    _subdivide(img, hm, cv, rng, xa, y0, xb, gy - 0.1, gpu, 5, 0.35)
    ty = y1 - 1.5
    _subdivide(img, hm, cv, rng, xa, ty + 0.1, xb, y1, misc, 4, 0.3)
    # 8 big cores: 2 columns x 4 rows, L3 cache spine between the columns
    cw = (xb - xa - 1.7) / 2
    rows = 4
    rh = (ty - gy) / rows
    for r in range(rows):
        ya, yb = gy + r * rh + 0.06, gy + (r + 1) * rh - 0.06
        for side in (0, 1):
            cx0 = xa if side == 0 else xb - cw
            # core = logic area + its own L2 cache array
            l2w = cw * 0.26
            if side == 0:
                _subdivide(img, hm, cv, rng, cx0, ya, cx0 + cw - l2w - 0.05, yb, core, 4, 0.3)
                _fill(img, cv, cx0 + cw - l2w, ya, cx0 + cw, yb, np.array(cache) * 0.8)
                rr = _fill(img, cv, cx0 + cw - l2w + 0.05, ya + 0.05, cx0 + cw - 0.05, yb - 0.05, np.array(cache) * 1.05)
            else:
                _subdivide(img, hm, cv, rng, cx0 + l2w + 0.05, ya, cx0 + cw, yb, core, 4, 0.3)
                _fill(img, cv, cx0, ya, cx0 + l2w, yb, np.array(cache) * 0.8)
                rr = _fill(img, cv, cx0 + 0.05, ya + 0.05, cx0 + l2w - 0.05, yb - 0.05, np.array(cache) * 1.05)
            r0, r1, c0, c1 = rr
            p = max(2, int(0.045 * cv.sx))
            img[r0:r1:p, c0:c1] *= 0.7
            hm[r0:r1, c0:c1] = 0.8
        # L3 slice
        sx0, sx1 = xa + cw + 0.08, xb - cw - 0.08
        r0, r1, c0, c1 = _fill(img, cv, sx0, ya, sx1, yb, np.array(cache) * rng.uniform(0.9, 1.1))
        p = max(2, int(0.04 * cv.sx))
        img[r0:r1, c0:c1:p] *= 0.72
        img[r0:r1:p * 6, c0:c1] *= 0.6
        hm[r0:r1, c0:c1] = 0.6
    # scribe seal ring
    ring = cv.new()
    cv.rect(ring, -DW / 2 + 0.12, -DH / 2 + 0.12, DW / 2 - 0.12, DH / 2 - 0.12, 1.0)
    inner = cv.new()
    cv.rect(inner, -DW / 2 + 0.24, -DH / 2 + 0.24, DW / 2 - 0.24, DH / 2 - 0.24, 1.0)
    ring = np.clip(ring - inner, 0, 1)
    img = pk.comp(img, (0.55, 0.45, 0.25), ring * 0.8)
    img = pk.blur(img, 0.45)
    # thin-film sheen variation
    sheen = pk.value_noise(h, w, 200, rng, 2)
    img *= (0.85 + 0.3 * sheen)[:, :, None]
    nrm = pk.normal_from_height(pk.blur(hm, 0.8), 1.2)
    lum = img.mean(axis=2)
    rough = np.clip(0.16 + (0.5 - hm) * 0.10 + (lum < 0.08) * 0.15, 0.05, 1)
    metal = np.full_like(rough, 0.82)
    orm = np.stack([np.ones_like(rough), rough, metal], axis=2)
    return pk.tex_material("cpu_die_floorplan", np.clip(img * 1.25, 0, 1), nrm, orm, color=(0.1, 0.2, 0.3, 1), metal=0.8, rough=0.2)


def tex_substrate(rng):
    n = pk.texsize(2048)
    E = 23.0
    cv = pk.Canvas(n, n, (-E, -E, E, E))
    copper = cv.new(); gold = cv.new(); silk = cv.new(); hole = cv.new()
    # fan-out buses from the die to the land grid
    tw, tp = 0.085, 0.2
    for side in (-1, 1):
        for g in range(7):
            yc = -7.2 + g * 2.4
            nT = 9
            l1 = 3.0 + abs(g - 3) * 0.9 + rng.uniform(0, 0.6)
            dy = (g - 3) * 1.25
            xs = side * (DW / 2 + 0.2)
            pts = [(xs, yc), (xs + side * l1, yc), (xs + side * (l1 + abs(dy)), yc + dy), (side * 21.3, yc + dy)]
            if abs(dy) < 1e-6:
                pts = [pts[0], pts[-1]]
            pk.bus(cv, copper, pts, nT, tp, tw)
            for k in range(nT):
                yy = yc + dy + (k - (nT - 1) / 2) * tp
                xv = side * (20.2 + 0.55 * (k % 3))
                cv.disc(copper, xv, yy, 0.13)
                cv.disc(hole, xv, yy, 0.05)
    for side in (-1, 1):
        for g in range(5):
            xc = -4.4 + g * 2.2
            nT = 8
            l1 = 2.0 + abs(g - 2) * 0.8 + rng.uniform(0, 0.4)
            dx = (g - 2) * 2.3
            ys = side * (DH / 2 + 0.2)
            pts = [(xc, ys), (xc, ys + side * l1), (xc + dx, ys + side * (l1 + abs(dx))), (xc + dx, side * 17.6)]
            if abs(dx) < 1e-6:
                pts = [pts[0], pts[-1]]
            pk.bus(cv, copper, pts, nT, tp, tw)
            for k in range(nT):
                xx = xc + dx + (k - (nT - 1) / 2) * tp
                yv = side * (16.6 + 0.5 * (k % 3))
                cv.disc(copper, xx, yv, 0.13)
                cv.disc(hole, xx, yv, 0.05)
    # corner via fields + diagonal buses
    for sx in (-1, 1):
        for sy in (-1, 1):
            pts = [(sx * 6.6, sy * 9.2), (sx * 9.5, sy * 12.1), (sx * 15.5, sy * 12.1), (sx * 19.0, sy * 15.6)]
            pk.bus(cv, copper, pts, 12, tp, tw)
            for i in range(9):
                for j in range(5):
                    x = sx * (12.0 + i * 0.95); y = sy * (13.4 + j * 0.9)
                    if abs(x) < 21.4 and abs(y) < 17.7 and rng.random() < 0.8 and not (abs(abs(x) - abs(y) - 3.4) < 1.6):
                        cv.disc(copper, x, y, 0.15); cv.disc(hole, x, y, 0.055)
    # capacitor lands under the IHS
    for (x, y, rot) in CAP_TOP:
        a, b = (0.62, 0.36) if rot == 0 else (0.36, 0.62)
        cv.rect(gold, x - a, y - b, x + a, y + b, 1.0, r=0.05)
    # die shadow / underfill keep-out
    cv.rect(copper, -DW / 2 - 0.5, -DH / 2 - 0.5, DW / 2 + 0.5, DH / 2 + 0.5, 0.0, mode="set")
    # gold fiducials, orientation triangle, test points
    cv.poly(gold, [(-21.6, -17.9), (-19.4, -17.9), (-21.6, -15.7)])
    for (x, y) in ((21.0, 17.3), (-21.0, 17.3), (21.0, -17.3)):
        cv.disc(gold, x, y, 0.42)
        cv.disc(copper, x, y, 0.8, 0.0, mode="erase")
        cv.disc(gold, x, y, 0.42)
    for i in range(6):
        cv.rect(gold, 16.4 + i * 0.75, -18.1, 16.9 + i * 0.75, -17.3, 1.0, r=0.08)
    cv.text(silk, "PK7 A2", -15.5, -17.75, 0.62)
    cv.text(silk, "2611", 12.4, 17.5, 0.6)
    # adhesive land of the IHS (dark sealant track)
    seal = cv.new(); seal_in = cv.new()
    cv.rect(seal, -FW / 2 + 0.3, -FH / 2 + 0.3, FW / 2 - 0.3, FH / 2 - 0.3, 1.0, r=2.4)
    cv.rect(seal_in, -CAVW / 2 - 0.5, -CAVH / 2 - 0.5, CAVW / 2 + 0.5, CAVH / 2 + 0.5, 1.0, r=1.6)
    seal = np.clip(seal - seal_in, 0, 1)
    ao = pk.contact_ao(cv, [(-DW / 2 - 0.2, -DH / 2 - 0.2, DW / 2 + 0.2, DH / 2 + 0.2)] +
                       [(x - 0.6, y - 0.4, x + 0.6, y + 0.4) for (x, y, r) in CAP_TOP], 0.7, 0.5)
    base, nrm, orm = pk.pcb_maps(cv, copper, silk, gold, hole, ao, mask_col="#07261A", copper_col="#16644A", rng=rng, rough_mask=0.5)
    base = pk.comp(base, (0.05, 0.055, 0.06), seal * 0.82)
    orm[:, :, 1] = orm[:, :, 1] * (1 - seal) + 0.75 * seal
    top = pk.tex_material("cpu_substrate_top", base, nrm, orm, orm_has_ao=True, color=(0.05, 0.2, 0.14, 1), rough=0.45)

    # underside: darker mask, via dots between the lands, capacitor lands in the centre window
    m = pk.texsize(1024)
    cv2 = pk.Canvas(m, m, (-E, -E, E, E))
    copper2 = cv2.new(); gold2 = cv2.new(); silk2 = cv2.new(); hole2 = cv2.new()
    for i in range(-21, 22):
        for j in range(-17, 18):
            if abs(i) <= 7 and abs(j) <= 6:
                continue
            cv2.rect(copper2, i - 0.42, j - 0.5, i + 0.42, j + 0.5, 0.55, r=0.2)
            cv2.disc(copper2, i + 0.5, j + 0.5, 0.11, 1.0)
    cv2.rect(copper2, -7.2, -6.2, 7.2, 6.2, 0.35, r=0.3)
    for (x, y, rot) in CAP_BOT:
        a, b = (0.62, 0.36) if rot == 0 else (0.36, 0.62)
        cv2.rect(gold2, x - a, y - b, x + a, y + b, 1.0, r=0.05)
    cv2.text(silk2, "PIKARA P7", 0, 17.9, 0.55)
    ao2 = pk.contact_ao(cv2, [(x - 0.6, y - 0.4, x + 0.6, y + 0.4) for (x, y, r) in CAP_BOT], 0.6, 0.45)
    b2, n2, o2 = pk.pcb_maps(cv2, copper2, silk2, gold2, hole2, ao2, mask_col="#0A2A1E", copper_col="#12402D", rng=rng, bump=0.8)
    bot = pk.tex_material("cpu_substrate_bottom", b2, n2, o2, orm_has_ao=True, color=(0.04, 0.16, 0.11, 1), rough=0.45)
    return top, bot


def tex_tim(rng):
    n = pk.texsize(512)
    hm = pk.value_noise(n, n, 24, rng, 4) + pk.value_noise(n, n, 4, rng, 2) * 0.4
    nrm = pk.normal_from_height(hm * 6, 1.6)
    r = np.clip(0.42 + (hm - 0.7) * 0.5, 0.2, 0.8)
    orm = np.stack([np.ones_like(r), r, np.full_like(r, 0.9)], axis=2)
    base = np.zeros((n, n, 3), np.float32) + np.array([0.62, 0.63, 0.65], np.float32)
    base *= (0.8 + 0.3 * hm / hm.max())[:, :, None]
    return pk.tex_material("cpu_tim_solder", base, nrm, orm, color=(0.6, 0.6, 0.62, 1), metal=0.9, rough=0.45)


# capacitor placement tables (x, y, rot) — also used by the textures
def _cap_tables():
    top = []
    for sx in (-1, 1):
        for c in range(3):
            x = sx * (DW / 2 + 1.7 + c * 1.9)
            for k in range(8):
                top.append((x, (k - 3.5) * 1.55, 0))
    for sy in (-1, 1):
        for r_ in range(2):
            y = sy * (DH / 2 + 1.25 + r_ * 1.45)
            for k in range(8):
                top.append(((k - 3.5) * 1.55, y, 1))
    bot = []
    for r_ in range(5):
        for k in range(8):
            bot.append(((k - 3.5) * 1.55, (r_ - 2) * 2.3, 0))
    return top, bot


CAP_TOP, CAP_BOT = _cap_tables()


# ----------------------------------------------------------------------------- geometry
def substrate_outline():
    """Rounded rectangle with two key notches on each long edge."""
    pts = []
    hw, hh, r, nr = SW / 2, SH / 2, 0.8, 0.75
    notch_x = (-14.0, 14.0)

    def corner(cx, cy, a0):
        return [(cx + r * math.cos(math.radians(a0 + 90 * i / 5)), cy + r * math.sin(math.radians(a0 + 90 * i / 5))) for i in range(6)]
    # bottom edge left -> right
    pts += corner(-hw + r, -hh + r, 180)
    for nx in notch_x:
        pts += [(nx - nr + nr * (1 - math.cos(math.pi * i / 8)), -hh + nr * math.sin(math.pi * i / 8)) for i in range(9)]
    pts += corner(hw - r, -hh + r, 270)
    pts += corner(hw - r, hh - r, 0)
    for nx in reversed(notch_x):
        pts += [(nx + nr - nr * (1 - math.cos(math.pi * i / 8)), hh - nr * math.sin(math.pi * i / 8)) for i in range(9)]
    pts += corner(-hw + r, hh - r, 90)
    return pts


def build_ihs(mat):
    z0 = ST + GAP
    top = z0 + 2.7
    n = pk.seg(10, 4)
    S = [pk.rsec(FW, FH, 2.6, z0, n),
         pk.rsec(FW, FH, 2.6, z0 + 0.72, n),
         pk.rsec(FW - 0.16, FH - 0.16, 2.55, z0 + 0.86, n),
         pk.rsec(FW - 0.5, FH - 0.5, 2.4, z0 + 0.92, n),
         pk.rsec(PW + 1.3, PH + 1.3, 2.5, z0 + 0.92, n),
         pk.rsec(PW + 0.45, PH + 0.45, 2.3, z0 + 1.08, n),
         pk.rsec(PW + 0.1, PH + 0.1, 2.2, z0 + 1.45, n),
         pk.rsec(PW, PH, 2.2, top - 0.5, n),
         pk.rsec(PW - 0.1, PH - 0.1, 2.15, top - 0.22, n),
         pk.rsec(PW - 0.4, PH - 0.4, 2.05, top - 0.05, n),
         pk.rsec(PW - 0.9, PH - 0.9, 1.9, top, n)]
    ihs = pk.loft("_ihs", S)
    cut = pk.box("_cut", CAVW, CAVH, 2.0, loc=(0, 0, z0 - 1.0 + (DIE_Z + DT + TIM_T - z0)), vbevel=1.4, vsegs=4)
    pk.boolean(ihs, cut)
    pk.clean(ihs, 1e-4)
    pk.uv_planar(ihs, (-17, -17, 17, 17))
    pk.assign(ihs, mat)
    pk.shade(ihs, 32)
    ihs.name = "ihs"; ihs.data.name = "ihs"
    return ihs


def build_cap_strip():
    body = pk.box("_capb", 0.62, 0.52, 0.48, loc=(0, 0, 0.26), bevel=0.04, segs=2)
    pk.assign(body, pk.material("cpu_cap_ceramic", "#B58B5E", metal=0.0, rough=0.55))
    ends = []
    for sx in (-1, 1):
        e = pk.box("_cape", 0.26, 0.56, 0.52, loc=(sx * 0.40, 0, 0.26), bevel=0.05, segs=2)
        pk.assign(e, pk.material("cpu_cap_terminal", (0.78, 0.78, 0.76, 1), metal=1.0, rough=0.32))
        ends.append(e)
    for o in [body] + ends:
        pk.apply_xform(o)
    cap = pk.join("_cap", [body] + ends)
    pk.shade(cap, 40)
    return pk.strip("cap_strip8", cap, 8, 1.55, axis=1)


def build_die_layers():
    """Micro-structure stack built 10 x 10 units wide, then scaled down into the die."""
    rng = np.random.default_rng(SEED + 5)
    root = pk.empty("die_layers")
    si = pk.material("cpu_micro_silicon", "#33405E", metal=0.6, rough=0.3)
    fin = pk.material("cpu_micro_fin", "#5E79B8", metal=0.4, rough=0.35)
    gate = pk.material("cpu_micro_gate", "#FFB547", metal=0.6, rough=0.3)
    via = pk.material("cpu_micro_via", (0.82, 0.84, 0.88, 1), metal=1.0, rough=0.3)
    cu = [pk.material("cpu_micro_m%d" % (i + 1), c, metal=1.0, rough=r) for i, (c, r) in enumerate(
        (("#B5683C", 0.34), ("#C27441", 0.34), ("#CD8246", 0.32), ("#D6934A", 0.3), ("#DCA448", 0.28), ("#E3B34A", 0.26)))]
    objs = []
    base = pk.box("_b", 10, 10, 1.2, loc=(0, 0, -0.6), bevel=0.06, segs=2); pk.assign(base, si)
    fins = []
    for i in range(20):
        f = pk.box("_f", 9.6, 0.13, 0.3, loc=(0, -4.75 + i * 0.5, 0.15), bevel=0.02, segs=1); pk.assign(f, fin); fins.append(f)
    for i in range(12):
        g = pk.box("_g", 0.22, 9.7, 0.46, loc=(-4.4 + i * 0.8, 0, 0.23), bevel=0.03, segs=1); pk.assign(g, gate); fins.append(g)
    for o in [base] + fins:
        pk.apply_xform(o)
    fet = pk.join("layer_fet", [base] + fins)
    pk.shade(fet, 40)
    fet.parent = root
    fet["explode"] = [0, 0, 0]; fet["label_zh"] = "電晶體層 (FinFET)"; fet["label_en"] = "Transistor layer"
    spec = [(0.16, 0.5, 0.14), (0.2, 0.56, 0.16), (0.3, 0.8, 0.22), (0.42, 1.05, 0.3), (0.7, 1.65, 0.42), (1.05, 2.3, 0.6)]
    z = 0.78
    for li, (wd, pitch, th) in enumerate(spec):
        along_y = (li % 2 == 0)
        parts = []
        ntr = int(9.6 / pitch)
        tracks = []
        for t in range(ntr):
            c = -(ntr - 1) * pitch / 2 + t * pitch
            # break each track into 1-3 segments
            cuts = sorted(rng.uniform(-4.2, 4.2, rng.integers(0, 3 if li < 4 else 2)).tolist())
            edges = [-4.8] + cuts + [4.8]
            for a, b in zip(edges[:-1], edges[1:]):
                a2, b2 = a + 0.18, b - 0.18
                if b2 - a2 < 0.6:
                    continue
                L = b2 - a2; mid = (a2 + b2) / 2
                if along_y:
                    w_ = pk.box("_w", wd, L, th, loc=(c, mid, z + th / 2), bevel=min(0.04, wd * 0.2), segs=1)
                else:
                    w_ = pk.box("_w", L, wd, th, loc=(mid, c, z + th / 2), bevel=min(0.04, wd * 0.2), segs=1)
                pk.assign(w_, cu[li]); parts.append(w_)
                tracks.append((c, a2, b2))
        # vias down to the previous layer
        gap = 0.3 + li * 0.05
        nv = max(10, int(46 - li * 7))
        for k in range(nv):
            c, a2, b2 = tracks[rng.integers(0, len(tracks))]
            if b2 - a2 <= 2.2 * wd:
                s = (a2 + b2) / 2
            else:
                s = rng.uniform(a2 + wd, b2 - wd)
            vs = wd * 0.72
            x, y = (c, s) if along_y else (s, c)
            v = pk.box("_v", vs, vs, gap + 0.04, loc=(x, y, z - gap / 2), bevel=0.0)
            pk.assign(v, via); parts.append(v)
        for o in parts:
            pk.apply_xform(o)
        lay = pk.join("layer_m%d" % (li + 1), parts)
        pk.shade(lay, 40)
        lay.parent = root
        lay["explode"] = [0, 0, (li + 1) * 0.9]
        lay["label_zh"] = "金屬層 M%d" % (li + 1); lay["label_en"] = "Metal layer M%d" % (li + 1)
        z += th + gap + 0.05
        objs.append(lay)
    root.scale = (MICRO_SCALE,) * 3
    root.location = (0, 0, DIE_Z + 0.08)
    return root


def build(lod):
    rng = np.random.default_rng(SEED)
    m_ihs = tex_ihs(rng)
    m_die = tex_die(rng)
    m_top, m_bot = tex_substrate(rng)
    m_tim = tex_tim(rng)
    m_edge = pk.material("cpu_substrate_edge", "#2C5A3F", metal=0.0, rough=0.6)
    m_gold = pk.material("cpu_gold_pad", (0.95, 0.72, 0.30, 1), metal=1.0, rough=0.26)
    m_fill = pk.material("cpu_underfill", "#15171A", metal=0.0, rough=0.35)
    m_si = pk.material("cpu_die_side", "#3A4252", metal=0.7, rough=0.25)

    # substrate
    sub = pk.prism("substrate", substrate_outline(), ST, bevel=0.06, segs=1)
    pk.assign_faces(sub, [m_top, m_bot, m_edge], lambda p: 0 if p.normal.z > 0.9 else (1 if p.normal.z < -0.9 else 2))
    E = 23.0
    pk.uv_const(sub, 0.5, 0.5)
    pk.uv_planar(sub, (-E, -E, E, E), faces=lambda p: p.normal.z > 0.9)
    pk.uv_planar(sub, (-E, -E, E, E), faces=lambda p: p.normal.z < -0.9, flip_u=True)
    pk.shade(sub, 30)
    pk.part(sub, 4, "基板 (PCB Substrate)", "Package substrate", (0, 0, 0))

    # die + underfill fillet
    die = pk.box("_die", DW, DH, DT, loc=(0, 0, DIE_Z + DT / 2), bevel=0.035, segs=2)
    pk.apply_xform(die)
    pk.assign_faces(die, [m_die, m_si], lambda p: 0 if p.normal.z > 0.9 else 1)
    pk.uv_const(die, 0.02, 0.02)
    pk.uv_planar(die, (-DW / 2, -DW, DW / 2, DW), faces=lambda p: p.normal.z > 0.9)
    fill = pk.prism("_fill", pk.rrect(DW + 0.7, DH + 0.7, 0.35, 4), 0.34, z0=ST - 0.02, bevel=0.0, taper=(DW + 0.05) / (DW + 0.7))
    pk.assign(fill, m_fill); pk.uv_const(fill)
    die = pk.join("die", [die, fill])
    pk.shade(die, 35)
    pk.part(die, 3, "矽晶粒 (Die)", "Silicon die", (0, 0, 11))

    # TIM
    tim = pk.box("tim", DW + 0.5, DH + 0.5, TIM_T, loc=(0, 0, DIE_Z + DT + TIM_T / 2), bevel=0.06, segs=2, vbevel=0.5)
    pk.apply_xform(tim)
    pk.uv_box(tim, 1 / 6.0)
    pk.assign(tim, m_tim); pk.shade(tim, 40)
    pk.part(tim, 2, "導熱介面材料 (TIM)", "Thermal interface material", (0, 0, 17))

    # IHS
    ihs = build_ihs(m_ihs)
    pk.part(ihs, 1, "金屬頂蓋 (IHS)", "Integrated heat spreader", (0, 0, 25))

    # die micro-structure
    dl = build_die_layers()
    pk.part(dl, 6, "晶粒內部結構（電晶體層與金屬導線層）", "Die micro-structure (transistors + interconnect)", (0, 0, 11), micro=True)
    dl["microScale"] = MICRO_SCALE

    # capacitors
    caps = pk.empty("caps")
    strip = build_cap_strip()
    strip.parent = caps
    first = True

    def place(x, y, z, rot_z, flip):
        nonlocal first
        rot = (math.pi if flip else 0.0, 0.0, rot_z)
        if first:
            strip.location = (x, y, z); strip.rotation_euler = rot; first = False
        else:
            pk.inst(strip, (x, y, z), rot=rot, parent=caps, name="cap_strip8")
    for sx in (-1, 1):
        for c in range(3):
            place(sx * (DW / 2 + 1.7 + c * 1.9), 0, ST, 0.0, False)
    for sy in (-1, 1):
        for r_ in range(2):
            place(0, sy * (DH / 2 + 1.25 + r_ * 1.45), ST, math.pi / 2, False)
    for r_ in range(5):
        place(0, (r_ - 2) * 2.3, 0.0, math.pi / 2, True)
    pk.part(caps, 5, "去耦電容 (MLCC)", "Decoupling capacitors", (0, 0, 0))

    # LGA lands (row strips, shared mesh data)
    pads = pk.empty("pads")
    pad = pk.prism("_pad", pk.rrect(0.66, 0.84, 0.24, pk.seg(3, 1)), 0.07, z0=-0.055, bevel=0.012 if lod == 0 else 0.0, segs=1, bevel_bottom=True)
    # drop the hidden top cap
    import bmesh
    bm = bmesh.new(); bm.from_mesh(pad.data)
    bmesh.ops.delete(bm, geom=[f for f in bm.faces if f.normal.z > 0.9 and f.calc_center_median().z > 0.0], context='FACES')
    bm.to_mesh(pad.data); bm.free()
    pk.assign(pad, m_gold)
    pk.shade(pad, 40)
    pad2 = pk.new_obj("_pad2", pad.data.copy())
    row_full = pk.strip("pad_row43", pad, 43, 1.0, axis=0)
    row_seg = pk.strip("pad_row14", pad2, 14, 1.0, axis=0)
    used_full = used_seg = False
    for j in range(-17, 18):
        if abs(j) <= 6:
            for sx in (-1, 1):
                if not used_seg:
                    row_seg.parent = pads; row_seg.location = (sx * 14.5, j, 0); used_seg = True
                else:
                    pk.inst(row_seg, (sx * 14.5, j, 0), parent=pads, name="pad_row14")
        else:
            if not used_full:
                row_full.parent = pads; row_full.location = (0, j, 0); used_full = True
            else:
                pk.inst(row_full, (0, j, 0), parent=pads, name="pad_row43")
    pk.part(pads, 7, "LGA 金屬接點", "LGA contact lands", (0, 0, -9))
    return {}


VIEWS = {
    "beauty": dict(az=32, el=34),
    "exploded": dict(az=32, el=16, explode=1.0),
    "material": dict(az=22, el=48, target=(-0.12, 0.08, 0.16), dist=0.85),
    "underside": dict(az=30, el=-38),
    "micro": dict(az=38, el=24, only=["die_layers"], scale={"die_layers": 1.0 / MICRO_SCALE}, explode=0.0),
}

if __name__ == "__main__":
    pk.run_model(
        "cpu", build, title_zh="桌上型處理器", category="hardware", script_file=os.path.abspath(__file__), views=VIEWS,
        seed=SEED, ao={"ihs": 1024},
        allow_overlap=[["ihs", "die"], ["ihs", "tim"], ["ihs", "caps"], ["die", "die_layers"], ["substrate", "caps"], ["substrate", "pads"]],
        notes={"axes": "Y up; IHS faces +Y; orientation triangle at -X/+Z corner",
               "micro": "die_layers is scaled by microScale inside the die; scale the node by 1/microScale for a microscopic shot. "
                        "Its children layer_fet, layer_m1..m6 carry their own explode extras (parent-local units)."},
        extra_manifest={"microScale": MICRO_SCALE},
    )
