# -*- coding: utf-8 -*-
"""gpu_card — dual-fan graphics card (original, procedural).

Parts: pcb, gpu_die, vram, vrm, heatsink, shroud, fan_L, fan_R, backplate, bracket, power_conn.
Clip: fan_spin (1 s, one full turn of both fans, linear, loopable).
Authoring: mm. Card lies flat, fans face +Z (glTF +Y), length along X, IO bracket at -X,
PCIe edge connector on the -Y edge (glTF +Z).
"""
import os
import sys
import math
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pk_common as pk
import pk_parts as pp
import pk_anim as pa
import bpy
import bmesh
from mathutils import Matrix, Vector

SEED = 31
PX0, PX1, PY0, PY1 = -114.0, 114.0, -50.0, 50.0     # PCB
PZ0, PZ1 = 3.0, 4.6
GX, GY = -5.0, -4.0                                 # GPU package centre
FAN_C = ((-56.0, 2.0), (52.0, 2.0))
FAN_R = 45.0
FAN_Z = 35.0
VRAM = [(-23, 29, 0), (-5, 29, 0), (13, 29, 0), (27, 14, 1), (27, -4, 1), (27, -22, 1), (-14, -37, 0), (4, -37, 0)]
CHOKE_L = [(-70.0, -38.0 + i * 10.6) for i in range(8)]
CHOKE_R = [(62.0, -20.0 + i * 11.0) for i in range(3)]
EXT = (-118.0, -59.0, 118.0, 59.0)                  # texture extent (2:1)
TAB_X0, TAB_X1, TAB_Y = -100.0, -11.0, -58.5


def pcb_outline():
    kx = TAB_X0 + 12.6
    return [(PX0, PY0), (TAB_X0 - 6, PY0), (TAB_X0 - 6, PY0 - 3.5), (TAB_X0 - 3.5, PY0 - 3.5), (TAB_X0 - 3.5, PY0),
            (TAB_X0, PY0), (TAB_X0, TAB_Y + 1), (TAB_X0 + 1, TAB_Y), (kx - 1.9, TAB_Y), (kx - 0.9, TAB_Y + 1), (kx - 0.9, PY0 + 0.5),
            (kx + 0.9, PY0 + 0.5), (kx + 0.9, TAB_Y + 1), (kx + 1.9, TAB_Y), (TAB_X1 - 1, TAB_Y), (TAB_X1, TAB_Y + 1), (TAB_X1, PY0),
            (PX1 - 2, PY0), (PX1, PY0 + 2), (PX1, PY1 - 2), (PX1 - 2, PY1), (PX0 + 2, PY1), (PX0, PY1 - 2)]


HOLES = [(GX - 29, GY - 29), (GX + 29, GY - 29), (GX - 29, GY + 29), (GX + 29, GY + 29), (-108, 44), (108, 44), (108, -44), (60, -44), (-96, -30)]


def tex_pcb(rng, top=True):
    w, h = (pk.texsize(2048), pk.texsize(1024)) if top else (pk.texsize(1024), pk.texsize(512))
    cv = pk.Canvas(w, h, EXT)
    copper = cv.new(); gold = cv.new(); silk = cv.new(); hole = cv.new()
    kx = TAB_X0 + 12.6
    pp.gold_fingers(cv, gold, TAB_X0 + 1.2, TAB_X1 - 1.0, TAB_Y + 0.6, PY0 - 1.6, 1.0, 0.68, skip=[(kx - 1.5, kx + 1.5)])
    keep = [(GX - 22, GY - 22, GX + 22, GY + 22)]
    rects = []
    if top:
        # GPU -> VRAM buses
        for (x, y, r) in VRAM:
            cw, ch = (14, 12) if r == 0 else (12, 14)
            keep.append((x - cw / 2, y - ch / 2, x + cw / 2, y + ch / 2))
            rects.append((x - cw / 2, y - ch / 2, x + cw / 2, y + ch / 2))
            dx, dy = x - GX, y - GY
            if abs(dx) > abs(dy):
                pts = [(GX + math.copysign(20.5, dx), GY + dy * 0.5), (x - math.copysign(cw / 2 + 0.3, dx), y)]
                mid = (pts[0][0] + pts[1][0]) / 2
                pts = [pts[0], (mid - abs(pts[1][1] - pts[0][1]) / 2 * math.copysign(1, dx), pts[0][1]),
                       (mid + abs(pts[1][1] - pts[0][1]) / 2 * math.copysign(1, dx), pts[1][1]), pts[1]]
            else:
                pts = [(GX + dx * 0.6, GY + math.copysign(20.5, dy)), (x, y - math.copysign(ch / 2 + 0.3, dy))]
                mid = (pts[0][1] + pts[1][1]) / 2
                pts = [pts[0], (pts[0][0], mid - abs(pts[1][0] - pts[0][0]) / 2 * math.copysign(1, dy)),
                       (pts[1][0], mid + abs(pts[1][0] - pts[0][0]) / 2 * math.copysign(1, dy)), pts[1]]
            pk.bus(cv, copper, pts, 16, 0.42, 0.2)
            cv.rect(silk, x - cw / 2 - 0.5, y - ch / 2 - 0.5, x + cw / 2 + 0.5, y + ch / 2 + 0.5, 1.0)
            cv.rect(silk, x - cw / 2 - 0.25, y - ch / 2 - 0.25, x + cw / 2 + 0.25, y + ch / 2 + 0.25, 0.0, mode="set")
        # PCIe differential pairs GPU -> fingers
        for i in range(16):
            xf = TAB_X0 + 16 + i * 4.4
            pts = [(GX - 18 + i * 2.2, GY - 21), (GX - 18 + i * 2.2, -36 - i * 0.25), (xf + 6, PY0 + 5.5), (xf, PY0 + 5.5), (xf, PY0 - 1.5)]
            if pts[2][0] > pts[1][0]:
                pts = [pts[0], (pts[0][0], PY0 + 5.5 + abs(pts[0][0] - xf)), (xf, PY0 + 5.5), (xf, PY0 - 1.5)]
            pk.bus(cv, copper, pts, 2, 0.5, 0.2)
        # power planes around the VRM
        for (x, y) in CHOKE_L:
            cv.rect(copper, x - 4.6, y - 4.6, x + 21, y + 4.6, 0.75, r=0.8)
            rects.append((x - 5, y - 5, x + 5, y + 5))
            keep.append((x - 14, y - 6, x + 22, y + 6))
        cv.rect(copper, -50, -40, GX - 23, 42, 0.6, r=2.0)
        for (x, y) in CHOKE_R:
            cv.rect(copper, x - 14, y - 4.8, x + 5, y + 4.8, 0.75, r=0.8)
            rects.append((x - 5, y - 5, x + 5, y + 5))
            keep.append((x - 14, y - 6, x + 14, y + 6))
        # GPU BGA land field
        for i in range(44):
            for j in range(44):
                cv.disc(gold, GX - 19.35 + i * 0.9, GY - 19.35 + j * 0.9, 0.24, 0.85)
        cv.rect(silk, GX - 21.2, GY - 21.2, GX + 21.2, GY + 21.2, 1.0)
        cv.rect(silk, GX - 20.9, GY - 20.9, GX + 20.9, GY + 20.9, 0.0, mode="set")
        cv.poly(silk, [(GX - 21.2, GY + 21.2), (GX - 17.5, GY + 21.2), (GX - 21.2, GY + 17.5)])
        cv.text(silk, "PIKARA G9  REV 1.0", 70, 44.5, 2.2, bold=True)
        cv.text(silk, "PG9-16G-D2  MADE IN TAIWAN", 72, 40.6, 1.4)
        cv.text(silk, "皮卡拉科學", 46, -45.5, 2.0)
        for i, (x, y, r) in enumerate(VRAM):
            cv.text(silk, "U%d" % (i + 2), x - 5.2, y + (8.2 if r == 0 else 9.2), 1.2)
        for i, (x, y) in enumerate(CHOKE_L):
            cv.text(silk, "L%d" % (i + 1), x + 6.4, y - 3.8, 1.1)
        for i in range(6):
            cv.text(silk, "PWM%d" % i, -50 + 0.0, -34 + i * 14, 1.0)
        rects.append((GX - 20, GY - 20, GX + 20, GY + 20))
    else:
        # back side: decoupling field under the GPU, big pours
        for i in range(18):
            for j in range(18):
                if (i + j) % 2 == 0:
                    cv.rect(gold, GX - 17 + i * 2.0 - 0.5, GY - 17 + j * 2.0 - 0.28, GX - 17 + i * 2.0 + 0.5, GY - 17 + j * 2.0 + 0.28, 1.0, r=0.05)
        cv.rect(copper, -104, -38, -30, 44, 0.6, r=2)
        cv.text(silk, "PIKARA G9", 60, 40, 2.6, bold=True)
        cv.text(silk, "94V-0  E428771", 60, 35, 1.4)
    pp.trace_field(cv, copper, hole, rng, (PX0 + 3, PY0 + 3, PX1 - 3, PY1 - 3), n=150 if top else 90, pitch=0.5, width=0.22, via_r=0.42, keepouts=keep)
    for (x, y) in HOLES:
        cv.disc(copper, x, y, 3.4, 0.0, mode="erase")
        cv.disc(gold, x, y, 2.9, 1.0)
        cv.disc(hole, x, y, 1.5, 1.0)
    ao = pk.contact_ao(cv, rects, 2.0, 0.5) if top else None
    base, nrm, orm = pk.pcb_maps(cv, copper, silk, gold, hole, ao, mask_col="#0A0C10", copper_col="#1C232E", rng=rng, rough_mask=0.4)
    return pk.tex_material("gpu_pcb_top" if top else "gpu_pcb_bottom", base, nrm, orm, orm_has_ao=top, color=(0.02, 0.02, 0.025, 1))


def tex_plastic(rng):
    n = pk.texsize(512)
    g = pk.value_noise(n, n, 2, rng, 2) * 0.7 + pk.value_noise(n, n, 5, rng, 2) * 0.3
    g = (g + np.roll(g, n // 2, 0) + np.roll(g, n // 2, 1)) / 3
    nrm = pk.normal_from_height(g * 2.0, 1.2)
    r = np.clip(0.52 + (g - g.mean()) * 0.5, 0.2, 0.9)
    orm = np.stack([np.ones_like(r), r, np.zeros_like(r)], axis=2)
    nf = pk.save_tex("gpu_plastic_normal", nrm, "png"); of = pk.save_tex("gpu_plastic_orm", orm, "png")
    black = pk.material("gpu_shroud_black", (0.035, 0.037, 0.042, 1), rough=0.5, normal=nf, orm=of, nstrength=0.6)
    yellow = pk.material("gpu_shroud_yellow", pk.hexc("#FFC400"), rough=0.45, normal=nf, orm=of, nstrength=0.5)
    return black, yellow


def tex_backplate(rng):
    w, h = pk.texsize(2048), pk.texsize(1024)
    cv = pk.Canvas(w, h, EXT)
    t = cv.new(); y = cv.new()
    cv.text(t, "PIKARA", 52, -26, 5.5, bold=True)  # v0.4: was 13
    cv.text(t, "G9 SERIES", 56, -34, 3.0)
    cv.text(t, "GRAPHICS", -80, 38, 3.2)
    cv.poly(y, [(-112, -46), (-60, -46), (-48, -34), (-112, -34)])
    cv.poly(y, [(-44, -46), (-34, -46), (-22, -34), (-32, -34)])
    cv.poly(y, [(-26, -46), (-21, -46), (-9, -34), (-14, -34)])
    bn, borm = pk.brushed_maps(max(w, h), rng, "x", strength=0.6, rough=0.4, rough_var=0.14, streak=320)
    bn = bn[:h, :w]; borm = borm[:h, :w]
    base = np.zeros((h, w, 3), np.float32) + np.array([0.075, 0.08, 0.09], np.float32)
    base = pk.comp(base, pk.hexrgb("#FFC400"), y)
    base = pk.comp(base, (0.62, 0.63, 0.65), t)
    hm = pk.blur(t, 1.0) * -1.2
    ne = pk.normal_from_height(hm, 1.5)
    bn[:, :, :2] = np.clip(bn[:, :, :2] + ne[:, :, :2] - 0.5, 0, 1)
    orm = borm.copy()
    orm[:, :, 1] = np.clip(orm[:, :, 1] - t * 0.12, 0.05, 1)
    orm[:, :, 2] = 0.9
    return pk.tex_material("gpu_backplate_brushed", base, bn, orm, normal_fmt="jpg", color=(0.08, 0.08, 0.09, 1), metal=0.9, rough=0.4)


def tex_sticker(rng):
    n = pk.texsize(512)
    cv = pk.Canvas(n, n, (-14, -14, 14, 14))
    ring = cv.new(); txt = cv.new(); core = cv.new()
    cv.disc(ring, 0, 0, 13.2, 1.0, inner=11.6)
    cv.disc(core, 0, 0, 10.9, 1.0)
    cv.text(txt, "PIKARA", 0, 1.2, 2.4, bold=True)
    cv.text(txt, "SCIENCE", 0, -2.4, 1.4)
    cv.poly(txt, [(-2.2, 6.2), (2.2, 6.2), (0, 9.2)])
    base = np.zeros((n, n, 3), np.float32) + np.array([0.03, 0.03, 0.035], np.float32)
    base = pk.comp(base, pk.hexrgb("#FFC400"), ring)
    base = pk.comp(base, (0.08, 0.085, 0.095), core)
    base = pk.comp(base, pk.hexrgb("#FFC400"), txt)
    sheen = pk.value_noise(n, n, 60, rng, 2)
    r = np.clip(0.22 + sheen * 0.1 + txt * 0.1, 0, 1)
    orm = np.stack([np.ones_like(r), r, np.clip(ring + txt, 0, 1) * 0.6], axis=2)
    return pk.tex_material("gpu_fan_sticker", base, None, orm, color=(0.05, 0.05, 0.05, 1), rough=0.25)


def tex_die(rng):
    n = pk.texsize(512)
    cv = pk.Canvas(n, n, (-12, -12, 12, 12))
    t = cv.new()
    cv.text(t, "PIKARA", 0, 3.4, 2.4, bold=True)
    cv.text(t, "G9-4080A", 0, -0.4, 1.7)
    cv.text(t, "TW 2611 A1", 0, -3.8, 1.3)
    cv.disc(t, -9.4, -9.9, 0.6)
    sheen = pk.value_noise(n, n, 120, rng, 2)
    base = np.zeros((n, n, 3), np.float32) + np.array([0.20, 0.22, 0.27], np.float32)
    base *= (0.85 + 0.3 * sheen)[:, :, None]
    base = pk.comp(base, (0.52, 0.54, 0.58), t * 0.85)
    r = np.clip(0.12 + t * 0.35, 0, 1)
    orm = np.stack([np.ones_like(r), r, np.full_like(r, 0.9)], axis=2)
    nrm = pk.normal_from_height(pk.blur(t, 0.6) * -1.0, 1.2)
    return pk.tex_material("gpu_die_silicon", base, nrm, orm, color=(0.2, 0.22, 0.27, 1), metal=0.9, rough=0.12)


# ----------------------------------------------------------------------------- geometry
def build_fan(m_blade, m_hub, m_sticker):
    """Fan centred on the origin (hub centre), axis +Z, 11 swept blades + tip ring."""
    nb = 11
    r0, r1 = 13.0, FAN_R - 1.4
    nu, nv = pk.seg(12, 6), pk.seg(8, 4)
    P = []
    for i in range(nu + 1):
        u = i / nu
        r = r0 + (r1 - r0) * u
        sweep = math.radians(46) * (u ** 1.25)
        chord = (13.0 + 12.0 * u) * (1.0 - 0.12 * max(0.0, u - 0.85) / 0.15)
        pitch = math.radians(40 - 18 * u)
        row = []
        for j in range(nv + 1):
            v = j / nv
            s = (v - 0.5) * chord
            ang = -sweep + (s * math.cos(pitch)) / r
            camber = 0.11 * chord * (1 - (2 * v - 1) ** 2)
            z = s * math.sin(pitch) * 0.72 + camber * 0.5 - 0.6
            row.append((r * math.cos(ang), r * math.sin(ang), z))
        P.append(row)
    blade = pk.grid_mesh("_blade", P)
    pk.solidify(blade, 1.1, offset=0.0)
    pk.shade(blade, 60)
    pk.assign(blade, m_blade); pk.uv_const(blade)
    blades = [blade]
    for k in range(1, nb):
        b = pk.new_obj("_blade%d" % k, blade.data.copy())
        b.data.transform(Matrix.Rotation(2 * math.pi * k / nb, 4, 'Z'))
        blades.append(b)
    hub = pk.lathe("_hub", [(0, 4.4), (10.5, 4.4), (12.6, 4.1), (13.6, 3.2), (14.0, 1.8), (14.0, -4.2), (13.4, -4.6), (0, -4.6)], segs=48)
    pk.assign(hub, m_hub); pk.uv_const(hub)
    st = pk.cyl("_stk", 11.6, 0.12, loc=(0, 0, 4.46), segs=48)
    pk.apply_xform(st)
    pk.assign(st, m_sticker); pk.uv_planar(st, (-14, -14, 14, 14))
    ring = pk.lathe("_ring", [(r1 - 0.2, -3.6), (r1 + 1.0, -3.6), (r1 + 1.2, -3.2), (r1 + 1.2, 2.6), (r1 + 1.0, 3.0), (r1 - 0.2, 3.0), (r1 - 0.2, -3.6)], segs=72)
    pk.assign(ring, m_blade); pk.uv_const(ring)
    fan = pk.join("fan", blades + [hub, st, ring])
    pk.clean(fan, 1e-4)
    pk.shade(fan, 50)
    return fan


def build_shroud(black, yellow, gloss):
    objs = []
    outline = pk.chamfer_poly([(-116, -50), (-102, -58), (102, -58), (118, -42), (118, 42), (104, 58), (-104, 58), (-116, 46)], 2.5)
    holes = [pk.circle_pts(FAN_R + 2.0, pk.seg(64, 24), cx, cy)[::-1] for (cx, cy) in FAN_C]
    top = pk.prism("_top", outline, 2.6, holes=holes, z0=37.0, bevel=0.6, segs=2)
    pk.assign(top, black); objs.append(top)
    skirt = pk.prism("_skirt", outline, 15.4, holes=[pk.offset_poly(outline, 2.2)[::-1]], z0=22.0, bevel=0.5, segs=2)
    pk.assign(skirt, black); objs.append(skirt)
    # side windows cut through the skirt on both long sides (fins visible through them)
    for sy in (-1, 1):
        for (xa, xb) in ((-92, -24), (20, 92)):
            cut = pk.prism_xz("_cut", [(xa + 6, 22.0 - 1), (xb - 6, 22.0 - 1), (xb, 30.5), (xa, 30.5)], sy * 60 - 6, sy * 60 + 6)
            pk.boolean(skirt, cut)
    for (cx, cy) in FAN_C:
        rr = FAN_R + 2.0
        rim = pk.lathe("_rim", [(rr + 5.2, 39.3), (rr + 4.6, 40.6), (rr + 1.2, 41.3), (rr + 0.2, 40.9), (rr, 39.6), (rr, 31.0), (rr + 1.6, 31.0), (rr + 1.6, 37.2), (rr + 5.2, 37.2), (rr + 5.2, 39.3)],
                       segs=96, loc=(cx, cy, 0))
        pk.apply_xform(rim); pk.assign(rim, gloss); objs.append(rim)
        # motor mount + struts under the fan
        mm = pk.cyl("_mm", 13.0, 2.2, loc=(cx, cy, 28.6), segs=40, bevel=0.5)
        pk.apply_xform(mm); pk.assign(mm, black); objs.append(mm)
        for k in range(4):
            a = math.radians(38 + 90 * k)
            st = pk.box("_strut", rr - 10.0, 3.0, 1.8, loc=(cx + math.cos(a) * (rr + 13.5) / 2, cy + math.sin(a) * (rr + 13.5) / 2, 28.4), bevel=0.5, segs=2, rot=(0, 0, a))
            pk.apply_xform(st); pk.assign(st, black); objs.append(st)
    # centre bridge hugging both rims
    R = FAN_R + 8.2
    ys = np.linspace(-55, 55, 34)
    left = []; right = []
    for y in ys:
        dl = R * R - (y - FAN_C[0][1]) ** 2
        xl = FAN_C[0][0] + math.sqrt(dl) if dl > 0 else -60
        dr = R * R - (y - FAN_C[1][1]) ** 2
        xr = FAN_C[1][0] - math.sqrt(dr) if dr > 0 else 60
        left.append((max(xl, -30 - 0.12 * abs(y)), y)); right.append((min(xr, 26 + 0.12 * abs(y)), y))
    bridge = right + left[::-1]
    o = pk.prism("_bridge", bridge, 1.9, z0=39.4, bevel=0.5, segs=2); pk.assign(o, gloss); objs.append(o)
    o = pk.prism("_bridge_y", [(-9.0, -54.5), (5.0, -54.5), (7.0, -44), (-11.0, -44)], 0.7, z0=41.2, bevel=0.2, segs=1); pk.assign(o, yellow); objs.append(o)
    o = pk.prism("_bridge_y2", [(-11.0, 44), (7.0, 44), (5.0, 54.5), (-9.0, 54.5)], 0.7, z0=41.2, bevel=0.2, segs=1); pk.assign(o, yellow); objs.append(o)
    # corner wedges with yellow accent trims and vent slots
    for fi, sx in ((0, -1), (1, 1)):
        cx, cy = FAN_C[fi]
        for sy in (-1, 1):
            wedge = [(cx + sx * 38, cy + sy * 39), (cx + sx * 56.5, cy + sy * 25), (cx + sx * 57, cy + sy * 45), (cx + sx * 47, cy + sy * 53.5), (cx + sx * 21, cy + sy * 53.5)]
            o = pk.prism("_wedge", wedge, 1.7, z0=39.4, bevel=0.45, segs=2); pk.assign(o, gloss); objs.append(o)
            trim = [(cx + sx * 39.5, cy + sy * 40.2), (cx + sx * 55.3, cy + sy * 28.2), (cx + sx * 55.3, cy + sy * 32.0), (cx + sx * 42.0, cy + sy * 42.2)]
            o = pk.prism("_trim", trim, 0.6, z0=41.0, bevel=0.15, segs=1); pk.assign(o, yellow); objs.append(o)
            for k in range(4):
                xa = cx + sx * (30 + k * 4.2)
                slot = [(xa - 1.1, cy + sy * 46.5), (xa + 1.1, cy + sy * 46.5), (xa + 1.1 - sx * 2.0, cy + sy * 52.0), (xa - 1.1 - sx * 2.0, cy + sy * 52.0)]
                o = pk.prism("_slot", slot, 0.45, z0=41.0, bevel=0.1, segs=1); pk.assign(o, black); objs.append(o)
    # screws
    steel = pk.material("gpu_screw_steel", (0.55, 0.56, 0.58, 1), metal=1.0, rough=0.35)
    for (x, y) in ((-110, 0), (112, 0), (-2, -50), (-2, 50), (-104, -50), (106, -50), (-104, 52), (106, 50)):
        s = pk.cyl("_scr", 1.9, 0.9, loc=(x, y, 39.6 + 0.45 + (1.9 if abs(x) < 10 else 0)), segs=16, bevel=0.3)
        pk.apply_xform(s); pk.assign(s, steel); objs.append(s)
    for o in objs:
        pk.uv_box(o, 1 / 24.0)
    sh = pk.join("shroud", objs)
    pk.clean(sh, 1e-5)
    pk.shade(sh, 38)
    return sh


def build_heatsink(rng):
    # v0.4: brushed, slightly darker aluminium; 0.80 / rough 0.34 blew out the fin tops under the key light + bloom
    alu = pk.material("gpu_fin_alu", (0.62, 0.63, 0.66, 1), metal=1.0, rough=0.46)
    cu = pk.material("gpu_heatpipe_copper", (0.92, 0.52, 0.32, 1), metal=1.0, rough=0.24)
    ni = pk.material("gpu_baseplate_nickel", (0.78, 0.78, 0.76, 1), metal=1.0, rough=0.2)
    objs = []
    fin = pk.prism_yz("_fin", [(-44, 10.2), (48, 10.2), (51, 13), (51, 28.2), (49, 30.2), (-47, 30.2), (-49, 28.2), (-49, 15), (-47, 12.5)], 0, 0.42)
    # folded top/bottom lips give the stack a closed, real look
    lipt = pk.box("_lip", 1.9, 94, 0.35, loc=(0.95, 1, 30.2 - 0.17))
    pk.apply_xform(lipt)
    f = pk.join("_fin1", [fin, lipt])
    pitch = 1.9
    n1 = int((94 - -100) / pitch)
    stack = pk.strip("_stack", f, n1, pitch, axis=0, centre=False)
    stack.data.transform(Matrix.Translation((-100, 0, 0)))
    pk.assign(stack, alu); objs.append(stack)
    # baseplate + VRAM/VRM contact frame
    bp = pk.box("_bp", 52, 52, 3.4, loc=(GX, GY, 6.75 + 1.7), bevel=0.5, segs=2, vbevel=3.0)
    pk.apply_xform(bp); pk.assign(bp, ni); objs.append(bp)
    fr = pk.prism("_frame", pk.rrect(150, 92, 4, 4, -20, 0), 1.4, z0=8.9, bevel=0.3, segs=1)
    pk.assign(fr, alu); objs.append(fr)
    # heatpipes
    for k, y in enumerate((-27, -11, 5, 21)):
        zt = 20.0 + (k % 2) * 4.0
        path = [(-98, y + GY, zt), (-44, y + GY, zt), (-30, y + GY, 9.2), (22, y + GY, 9.2), (36, y + GY, zt), (92, y + GY, zt)]
        pts = pk.fillet_path(path, 9.0, pk.seg(8, 4))
        p = pk.sweep("_pipe", pts, 3.0, segs=16)
        pk.assign(p, cu); objs.append(p)
        for xe in (-98, 92):
            cap = pk.uvsphere("_pc", 3.0, loc=(xe, y + GY, zt), segs=16, rings=8, scale=(1.4, 1, 1))
            pk.apply_xform(cap); pk.assign(cap, cu); objs.append(cap)
    for o in objs:
        pk.uv_box(o, 1 / 30.0)
    hs = pk.join("heatsink", objs)
    pk.shade(hs, 40)
    return hs


def build_bracket():
    steel = pk.material("gpu_bracket_steel", (0.62, 0.63, 0.65, 1), metal=1.0, rough=0.3)
    dark = pk.material("gpu_port_cavity", (0.015, 0.015, 0.018, 1), rough=0.6)
    goldm = pk.material("gpu_port_gold", (0.95, 0.72, 0.30, 1), metal=1.0, rough=0.3)
    X = PX0 - 2.6
    outline = [(-66, 6.5), (-62, 2.0), (56, 2.0), (59, 5.0), (59, 39.5), (56, 41.5), (-62, 41.5), (-66, 37)]
    holes = []
    ports = [("hdmi", -34), ("dp", -12), ("dp", 10), ("dp", 32)]
    for kind, y in ports:
        if kind == "hdmi":
            holes.append([(y - 7.6, 10.6), (y - 7.6, 7.2), (y - 5.6, 5.2), (y + 5.6, 5.2), (y + 7.6, 7.2), (y + 7.6, 10.6)])
        else:
            holes.append([(y - 8.3, 10.4), (y - 8.3, 5.4), (y + 6.6, 5.4), (y + 8.3, 7.1), (y + 8.3, 10.4)])
    # vent slots in the second slot row
    for i in range(13):
        y = -52 + i * 8.2
        holes.append(pk.rrect(5.6, 14.0, 1.6, 3, y, 28.5))
    for i in range(3):
        holes.append(pk.rrect(3.0, 6.0, 1.2, 3, -55 + i * 5, 12))
    plate = pk.prism_yz("_plate", outline, X - 0.9, X, holes=[h[::-1] for h in holes], bevel=0.15, segs=1)
    pk.assign(plate, steel)
    objs = [plate]
    lip = pk.prism("_lip", [(X - 10.5, 56.2), (X, 56.2), (X, 59), (X - 10.5, 59)], 39.5, z0=2.0, bevel=0.2, segs=1)
    # the screw lip is bent 90 degrees at the top of the bracket: a plate in the XZ plane
    pk.assign(lip, steel); objs.append(lip)
    tab = pk.prism_yz("_tab", [(-75, 14), (-73, 11), (-66, 11), (-66, 33), (-73, 33), (-75, 30)], X - 0.9, X, bevel=0.15, segs=1)
    pk.assign(tab, steel); objs.append(tab)
    for kind, y in ports:
        wdt = 15.0 if kind == "hdmi" else 16.4
        shell = pk.box("_sh", 13.0, wdt, 5.6, loc=(X + 6.6, y, PZ1 + 3.3), bevel=0.35, segs=2)
        pk.apply_xform(shell); pk.assign(shell, steel); objs.append(shell)
        cav = pk.box("_cav", 0.5, wdt - 2.2, 3.6, loc=(X + 0.02, y, PZ1 + 3.3))
        pk.apply_xform(cav); pk.assign(cav, dark); objs.append(cav)
        tongue = pk.box("_tg", 5.0, wdt - 5.0, 0.9, loc=(X + 2.2, y, PZ1 + 3.1), bevel=0.15, segs=1)
        pk.apply_xform(tongue); pk.assign(tongue, goldm); objs.append(tongue)
    for o in objs:
        pk.uv_box(o, 1 / 30.0)
    br = pk.join("bracket", objs)
    pk.shade(br, 40)
    return br


def build_power():
    blk = pk.material("gpu_conn_black", (0.03, 0.03, 0.034, 1), rough=0.42)
    goldm = pk.material("gpu_port_gold", (0.95, 0.72, 0.30, 1), metal=1.0, rough=0.3)
    cx, cy = 104.0, 43.8
    holes = []
    for i in range(4):
        for j in range(2):
            hx, hz = cx - 6.3 + i * 4.2, PZ1 + 2.6 + j * 4.2
            if (i + j) % 2 == 0:
                holes.append(pk.rrect(3.2, 3.2, 0.3, 2, hx, hz))
            else:
                holes.append(pk.chamfer_poly([(hx - 1.6, hz - 1.6), (hx + 1.6, hz - 1.6), (hx + 1.6, hz + 1.6), (hx - 1.6, hz + 1.6)], [0, 0, 1.0, 1.0]))
    body = pk.prism_xz("_pw", pk.rrect(18.2, 9.4, 0.6, 3, cx, PZ1 + 4.7), cy - 5.5, cy + 5.5, holes=[h[::-1] for h in holes], bevel=0.25, segs=2)
    # prism_xz 'top' faces -Y; flip so the sockets open towards +Y (card top edge)
    body.data.transform(Matrix.Translation((0, 2 * cy, 0)) @ Matrix.Scale(-1, 4, (0, 1, 0)))
    bm = bmesh.new(); bm.from_mesh(body.data); bmesh.ops.reverse_faces(bm, faces=bm.faces[:]); bm.to_mesh(body.data); bm.free()
    pk.assign(body, blk)
    objs = [body]
    back = pk.box("_pwb", 17.6, 3.0, 8.8, loc=(cx, cy - 3.6, PZ1 + 4.7)); pk.apply_xform(back); pk.assign(back, blk); objs.append(back)
    latch = pk.box("_latch", 4.2, 9.0, 1.2, loc=(cx, cy + 0.5, PZ1 + 9.4 + 0.9), bevel=0.3, segs=2); pk.apply_xform(latch); pk.assign(latch, blk); objs.append(latch)
    hook = pk.box("_hook", 4.2, 1.6, 2.2, loc=(cx, cy + 4.4, PZ1 + 9.4 + 1.3), bevel=0.3, segs=2); pk.apply_xform(hook); pk.assign(hook, blk); objs.append(hook)
    for i in range(4):
        for j in range(2):
            pin = pk.box("_pin", 1.0, 7.0, 1.0, loc=(cx - 6.3 + i * 4.2, cy + 0.6, PZ1 + 2.6 + j * 4.2), bevel=0.15, segs=1)
            pk.apply_xform(pin); pk.assign(pin, goldm); objs.append(pin)
    for o in objs:
        pk.uv_box(o, 1 / 20.0)
    pw = pk.join("power_conn", objs)
    pk.shade(pw, 40)
    return pw


def build(lod):
    rng = np.random.default_rng(SEED)
    m_top = tex_pcb(rng, True)
    m_bot = tex_pcb(rng, False)
    black, yellow = tex_plastic(rng)
    gloss = pk.material("gpu_shroud_gloss", (0.022, 0.023, 0.027, 1), rough=0.22, coat=0.5, coat_rough=0.08)
    m_back = tex_backplate(rng)
    m_stk = tex_sticker(rng)
    m_die = tex_die(rng)
    m_edge = pk.material("gpu_pcb_edge", "#3A3327", rough=0.6)

    # --- pcb
    pcb = pk.prism("pcb", pcb_outline(), PZ1 - PZ0, holes=[pk.circle_pts(1.6, 16, x, y)[::-1] for (x, y) in HOLES], z0=PZ0, bevel=0.1, segs=1)
    pk.assign_faces(pcb, [m_top, m_bot, m_edge], lambda p: 0 if p.normal.z > 0.9 else (1 if p.normal.z < -0.9 else 2))
    pk.uv_const(pcb, 0.5, 0.01)
    pk.uv_planar(pcb, EXT, faces=lambda p: p.normal.z > 0.9)
    pk.uv_planar(pcb, EXT, faces=lambda p: p.normal.z < -0.9, flip_u=True)
    pk.shade(pcb, 30)
    pk.part(pcb, 9, "顯示卡電路板 (PCB)", "Printed circuit board", (0, 0, 0))

    # --- gpu package
    sub_m = pk.material("gpu_pkg_substrate", "#123528", rough=0.45)
    objs = []
    sub = pk.box("_sub", 40, 40, 1.15, loc=(GX, GY, PZ1 + 0.25 + 0.575), bevel=0.12, segs=2, vbevel=0.8); pk.apply_xform(sub); pk.assign(sub, sub_m); pk.uv_const(sub); objs.append(sub)
    balls = pk.box("_balls", 38.6, 38.6, 0.3, loc=(GX, GY, PZ1 + 0.13)); pk.apply_xform(balls)
    pk.assign(balls, pk.material("solder_ball", (0.78, 0.78, 0.8, 1), metal=1.0, rough=0.3)); pk.uv_const(balls); objs.append(balls)
    die = pk.box("_die", 22, 24, 0.8, loc=(GX, GY, PZ1 + 1.4 + 0.4), bevel=0.05, segs=2); pk.apply_xform(die)
    pk.assign_faces(die, [m_die, pk.material("gpu_die_side", (0.12, 0.13, 0.16, 1), metal=0.8, rough=0.25)], lambda p: 0 if p.normal.z > 0.9 else 1)
    pk.uv_const(die, 0.02, 0.02)
    pk.uv_planar(die, (GX - 12, GY - 12, GX + 12, GY + 12), faces=lambda p: p.normal.z > 0.9)
    objs.append(die)
    stiff = pk.prism("_stiff", pk.rrect(39.2, 39.2, 0.8, 3, GX, GY), 0.5, holes=[pk.rrect(31, 33, 0.6, 3, GX, GY)[::-1]], z0=PZ1 + 1.4, bevel=0.1, segs=1)
    pk.assign(stiff, pk.material("gpu_pkg_stiffener", (0.6, 0.61, 0.63, 1), metal=1.0, rough=0.4)); pk.uv_const(stiff); objs.append(stiff)
    for i in range(12):
        for sx in (-1, 1):
            c = pp.mlcc("_gc", 1.0, 0.5, 0.5); c.location = (GX + sx * 13.2, GY - 9.9 + i * 1.8, PZ1 + 1.4); pk.apply_xform(c); objs.append(c)
    gd = pk.join("gpu_die", objs)
    pk.shade(gd, 40)
    pk.part(gd, 6, "GPU 晶片 (BGA 封裝與晶粒)", "GPU package and die", (0, 0, 26))

    # --- vram
    vr = pk.empty("vram")
    mk = pp.chip_marking("gpu_vram_marking", 14, 12, ["PIKARA", "PG6X16-20", "2611 TW"], res=512)
    chip = pp.ic("vram_chip", 14, 12, 1.1, mk, lead="bga")
    pp.scatter(chip, [(x, y, PZ1, math.pi / 2 if r else 0.0) for (x, y, r) in VRAM], vr, name="vram_chip")
    pk.part(vr, 7, "顯示記憶體 (VRAM) ×8", "Video memory x8", (0, 0, 17))

    # --- vrm
    vm = pk.empty("vrm")
    ch = pp.choke("vrm_choke", 9.4, 5.0, "R22")
    pp.scatter(ch, [(x, y, PZ1) for (x, y) in CHOKE_L + CHOKE_R], vm, name="vrm_choke")
    mf = pp.mosfet("vrm_mosfet", 5.0, 6.0, 1.0)
    pp.scatter(mf, [(x + 11.5, y, PZ1, math.pi / 2) for (x, y) in CHOKE_L] + [(x - 10.5, y, PZ1, math.pi / 2) for (x, y) in CHOKE_R], vm, name="vrm_mosfet")
    cp = pp.solid_cap("vrm_cap", 3.1, 5.0, accent="#FFC400")
    pp.scatter(cp, [(-83.0, -41 + i * 8.6, PZ1) for i in range(11)] + [(73.5, -24 + i * 8.0, PZ1) for i in range(4)], vm, name="vrm_cap")
    ctl = pp.ic("vrm_controller", 6, 6, 0.9, pp.chip_marking("gpu_pwm_marking", 6, 6, ["PK", "8318"], res=256, seed=8), lead="qfn")
    ctl.parent = vm; ctl.location = (-46, 40, PZ1)
    sm = pp.mlcc("vrm_mlcc", 2.0, 1.25, 1.1)
    pp.scatter(sm, [(-52.5, -40 + i * 3.3, PZ1) for i in range(22)] + [(48, -28 + i * 3.4, PZ1) for i in range(10)], vm, name="vrm_mlcc")
    pk.part(vm, 8, "供電模組 (VRM：電感、MOSFET、固態電容)", "Power delivery (chokes, MOSFETs, capacitors)", (0, 0, 8))

    # --- heatsink
    hs = build_heatsink(rng)
    pk.part(hs, 5, "散熱鰭片與熱導管", "Fin stack, heatpipes and baseplate", (0, 0, 40))

    # --- shroud
    sh = build_shroud(black, yellow, gloss)
    pk.part(sh, 2, "風扇外罩", "Shroud", (0, 0, 66))

    # --- fans
    m_blade = pk.material("gpu_fan_blade", (0.03, 0.032, 0.036, 1), rough=0.3, coat=0.3, coat_rough=0.1)
    m_hub = pk.material("gpu_fan_hub", (0.025, 0.026, 0.03, 1), rough=0.35)
    fan = build_fan(m_blade, m_hub, m_stk)
    fan.name = "fan_L"; fan.location = (FAN_C[0][0], FAN_C[0][1], FAN_Z)
    fan_r = pk.inst(fan, (FAN_C[1][0], FAN_C[1][1], FAN_Z), name="fan_R")
    pk.part(fan, 1, "左風扇", "Left fan", (0, 0, 98))
    pk.part(fan_r, 1, "右風扇", "Right fan", (0, 0, 98))
    fan_r["order"] = 1
    for f in (fan, fan_r):
        pa.spin_clip(f, "fan_spin", 1.0, axis=2, turns=-1.0)

    # --- backplate
    bp_out = pk.chamfer_poly([(PX0 - 1, PY0 - 1.5), (PX1 + 2, PY0 - 1.5), (PX1 + 2, PY1 + 2), (PX0 - 1, PY1 + 2)], 3.0)
    bh = [pk.rrect(30, 30, 2.5, 3, GX, GY)[::-1]]
    for i in range(7):
        bh.append(pk.chamfer_poly([(40 + i * 9.0, 24), (45 + i * 9.0, 24), (50 + i * 9.0, 42), (45 + i * 9.0, 42)], 0.6)[::-1])
    bp = pk.prism("backplate", bp_out, 1.5, holes=bh, z0=0.0, bevel=0.35, segs=2)
    pk.assign(bp, m_back)
    pk.uv_planar(bp, EXT, flip_u=True)
    pk.shade(bp, 35)
    pk.part(bp, 10, "金屬背板", "Backplate", (0, 0, -26))

    br = build_bracket()
    pk.part(br, 3, "I/O 擋板與顯示輸出埠 (HDMI / DisplayPort)", "IO bracket with HDMI / DP ports", (-40, 0, 0))
    pw = build_power()
    pk.part(pw, 4, "8-pin 外接電源插座", "8-pin power connector", (0, 34, 0))
    return {}


VIEWS = {
    "beauty": dict(az=28, el=38),
    "exploded": dict(az=30, el=14, explode=1.0),
    "material": dict(az=14, el=30, target=(-0.20, 0.15, 0.10), dist=0.75),
    "underside": dict(az=150, el=-35),
    "pcb": dict(az=20, el=52, only=["pcb", "gpu_die", "vram", "vrm", "bracket", "power_conn"]),
}

if __name__ == "__main__":
    pk.run_model(
        "gpu_card", build, title_zh="雙風扇顯示卡", category="hardware", script_file=os.path.abspath(__file__), views=VIEWS,
        mounts=lambda f, ctx: {"pcie_edge": pk.model_pt(((TAB_X0 + TAB_X1) / 2, TAB_Y, (PZ0 + PZ1) / 2)),
                               "fan_L": pk.model_pt((FAN_C[0][0], FAN_C[0][1], FAN_Z)), "fan_R": pk.model_pt((FAN_C[1][0], FAN_C[1][1], FAN_Z))},
        seed=SEED, ao={"shroud": 2048, "heatsink": 1024, "fan_L": 1024, "backplate": 1024, "bracket": 512},
        allow_overlap=[["pcb", "gpu_die"], ["pcb", "vram"], ["pcb", "vrm"], ["heatsink", "gpu_die"], ["heatsink", "vram"], ["heatsink", "vrm"],
                       ["heatsink", "shroud"], ["shroud", "fan_L"], ["shroud", "fan_R"], ["heatsink", "fan_L"], ["heatsink", "fan_R"],
                       ["pcb", "bracket"], ["pcb", "power_conn"], ["pcb", "backplate"], ["bracket", "shroud"], ["bracket", "backplate"],
                       ["bracket", "heatsink"], ["shroud", "power_conn"], ["heatsink", "power_conn"], ["pcb", "heatsink"], ["pcb", "shroud"],
                       ["shroud", "vrm"], ["shroud", "vram"], ["shroud", "gpu_die"]],
        notes={"axes": "card lies flat: fans face +Y, length along X, IO bracket at -X, PCIe edge connector towards +Z",
               "mounts": "pcie_edge = centre of the bottom edge of the gold-finger tab (model space); seat it on motherboard mounts.pcie after rotating the card +90 deg about X",
               "fans": "fan_L / fan_R origins are at the hub centres; spin about the node's local Y axis (clip fan_spin = one turn in 1 s)"},
    )
