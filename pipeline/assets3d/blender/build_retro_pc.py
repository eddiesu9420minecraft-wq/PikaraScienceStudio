# -*- coding: utf-8 -*-
"""retro_pc — generic 1980s beige desktop computer (original design, not a copy of any product).

Parts: monitor, screen (material `screen_glass`, emissive-capable, UV 0..1 across the picture area),
case, drives, keyboard.
Authoring: mm, front of the machine faces -Y (glTF +Z), Z up.
"""
import os
import sys
import math
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pk_common as pk
import bpy
import bmesh
from mathutils import Matrix, Vector

SEED = 51
CW, CD, CH = 500.0, 410.0, 145.0           # case
FY = -CD / 2                               # case front plane
MZ = CH + 46.0                             # monitor housing bottom
MW, MH, MD = 372.0, 304.0, 340.0
MCZ = MZ + MH / 2
SCR_W, SCR_H = 270.0, 204.0
KW, KD = 468.0, 186.0
KY = FY - 60.0 - KD / 2                    # keyboard centre y
U = 19.0                                   # key unit

ROWS = [
    ([1] * 13 + [2], ["ESC", "1", "2", "3", "4", "5", "6", "7", "8", "9", "0", "-", "=", "BKSP"]),
    ([1.5] + [1] * 12 + [1.5], ["TAB", "Q", "W", "E", "R", "T", "Y", "U", "I", "O", "P", "[", "]", "\\"]),
    ([1.75] + [1] * 11 + [2.25], ["CTRL", "A", "S", "D", "F", "G", "H", "J", "K", "L", ";", "'", "ENTER"]),
    ([2.25] + [1] * 10 + [2.75], ["SHIFT", "Z", "X", "C", "V", "B", "N", "M", ",", ".", "/", "SHIFT"]),
    ([1.5, 1.5, 7, 1.5, 1.5, 1, 1], ["ALT", "", "", "", "CAPS", "INS", "DEL"]),
]
NUMPAD = [["7", "8", "9", "-"], ["4", "5", "6", "+"], ["1", "2", "3", "*"], ["0", ".", "/", "="], ["NUM", "SCR", "PRT", "BRK"]]
FKEYS = [["F1", "F2"], ["F3", "F4"], ["F5", "F6"], ["F7", "F8"], ["F9", "F10"]]


def key_layout():
    """-> list of (x, y, width_u, legend, grey) in keyboard-local mm (origin = keyboard centre)."""
    keys = []
    main_w = 15 * U
    total = 2 * U + 9 + main_w + 9 + 4 * U
    x0 = -total / 2
    ytop = 2 * U
    for r, row in enumerate(FKEYS):
        for c, lg in enumerate(row):
            keys.append((x0 + (c + 0.5) * U, ytop - r * U, 1, lg, True))
    mx0 = x0 + 2 * U + 9
    for r, (ws, lgs) in enumerate(ROWS):
        x = mx0
        for w, lg in zip(ws, lgs):
            grey = len(lg) > 1 or lg == ""
            if lg == "" and w > 3:
                grey = False
            keys.append((x + w * U / 2, ytop - r * U, w, lg, grey))
            x += w * U
    nx0 = mx0 + main_w + 9
    for r, row in enumerate(NUMPAD):
        for c, lg in enumerate(row):
            keys.append((nx0 + (c + 0.5) * U, ytop - r * U, 1, lg, len(lg) > 1 or c == 3))
    return keys


def tex_plastic(rng):
    n = pk.texsize(512)
    g = pk.value_noise(n, n, 2, rng, 2) * 0.6 + pk.value_noise(n, n, 6, rng, 2) * 0.4
    g = (g + np.roll(g, n // 2, 0) + np.roll(g, n // 2, 1)) / 3
    nrm = pk.normal_from_height(g * 2.2, 1.2)
    r = np.clip(0.5 + (g - g.mean()) * 0.6, 0.2, 0.9)
    orm = np.stack([np.ones_like(r), r, np.zeros_like(r)], axis=2)
    nf = pk.save_tex("retro_plastic_normal", nrm, "png"); of = pk.save_tex("retro_plastic_orm", orm, "png")
    mk = lambda name, col, ns=0.7: pk.material(name, pk.hexc(col), rough=0.5, normal=nf, orm=of, nstrength=ns)
    return {"beige": mk("retro_beige", "#D9CDB2"), "beige_dark": mk("retro_beige_dark", "#B7AA8D"),
            "beige_light": mk("retro_beige_light", "#E6DCC6"), "brown": mk("retro_drive_black", "#1E1B18", 0.5),
            "grey": mk("retro_grey", "#8F8A80")}


def tex_keys(rng, keys):
    w, h = pk.texsize(2048), pk.texsize(1024)
    cv = pk.Canvas(w, h, (-KW / 2, -KW / 4, KW / 2, KW / 4))
    legend = cv.new(); grey = cv.new()
    for (x, y, wu, lg, g) in keys:
        if g:
            cv.rect(grey, x - wu * U / 2 + 0.5, y - U / 2 + 0.5, x + wu * U / 2 - 0.5, y + U / 2 - 0.5, 1.0)
        if lg:
            hgt = 4.6 if len(lg) == 1 else 2.5
            cv.text(legend, lg, x - (0 if len(lg) > 1 else 2.2), y + (2.4 if len(lg) == 1 else 0.0), hgt, bold=True)
    base = np.zeros((h, w, 3), np.float32) + np.array(pk.hexrgb("#E4DAC4"), np.float32)
    base = pk.comp(base, pk.hexrgb("#A9A294"), grey)
    base = pk.comp(base, (0.12, 0.11, 0.10), pk.blur(legend, 0.4))
    grain = pk.value_noise(h, w, 3, rng, 2)
    r = np.clip(0.48 + (grain - 0.5) * 0.2, 0, 1)
    orm = np.stack([np.ones_like(r), r, np.zeros_like(r)], axis=2)
    nrm = pk.normal_from_height(grain * 1.0, 1.0)
    return pk.tex_material("retro_keycaps", base, nrm, orm, color=pk.hexc("#E4DAC4"), rough=0.5)


def tex_badge(rng):
    w, h = pk.texsize(512), pk.texsize(128)
    cv = pk.Canvas(w, h, (-40, -10, 40, 10))
    t = cv.new(); s = cv.new()
    cv.text(t, "PIKARA", -14, 0.5, 8.0, bold=True)
    cv.text(t, "PC-84", 22, 0.5, 5.0)
    for i in range(4):
        cv.rect(s, -40, -9.0 + i * 1.6, 40, -8.2 + i * 1.6, 1.0)
    base = np.zeros((h, w, 3), np.float32) + np.array([0.62, 0.63, 0.64], np.float32)
    base = pk.comp(base, pk.hexrgb("#FFC400"), s * 0.0)
    base = pk.comp(base, (0.07, 0.07, 0.08), t)
    stripe = cv.new(); cv.rect(stripe, -40, -10, 40, -7.2, 1.0)
    base = pk.comp(base, pk.hexrgb("#FFC400"), stripe)
    bn, borm = pk.brushed_maps(max(w, h), rng, "x", strength=0.5, rough=0.34, rough_var=0.1)
    return pk.tex_material("retro_badge", base, bn[:h, :w], borm[:h, :w], color=(0.6, 0.6, 0.6, 1), metal=1.0, rough=0.34)


def keycap(wu, row):
    w = wu * U - 1.6
    d = U - 1.6
    ht = 9.5 + (1.5 if row in (0, 4) else 0.0)
    bm = bmesh.new()
    n = pk.seg(3, 1)
    secs = [pk.rsec(w, d, 1.6, 0.0, n), pk.rsec(w - 0.6, d - 0.6, 1.6, ht * 0.45, n),
            pk.rsec(w - 3.6, d - 3.2, 1.8, ht - 1.0, n, cy=0.5), pk.rsec(w - 4.6, d - 4.4, 1.6, ht - 0.25, n, cy=0.5),
            pk.rsec(w - 6.4, d - 6.4, 1.2, ht - 0.75, n, cy=0.5)]
    k = pk.loft("_k", secs, cap=(False, True))
    return k


def build_keyboard(M, keys, m_keys):
    objs = []
    # wedge body (side profile extruded along X), key well recessed by a boolean
    prof = [(-KD / 2, 0), (KD / 2, 0), (KD / 2, 34), (KD / 2 - 10, 40), (KD / 2 - 34, 40), (-KD / 2 + 4, 17), (-KD / 2, 13)]
    body = pk.prism_yz("_kb", prof, -KW / 2, KW / 2, bevel=2.0, segs=3)
    slope = math.atan2(40 - 17, (KD / 2 - 34) - (-KD / 2 + 4))
    cut = pk.box("_kc", KW - 26, 5 * U + 9, 30, loc=(0, 0, 0), bevel=0.0)
    cut.rotation_euler = (slope, 0, 0)
    cy = -8.0
    zc = 17 + (cy - (-KD / 2 + 4)) * math.tan(slope)
    cut.location = (0, cy - math.sin(slope) * 9.0, zc + math.cos(slope) * 9.0)
    pk.apply_xform(cut)
    pk.boolean(body, cut)
    pk.clean(body, 1e-4)
    pk.assign(body, M["beige"]); pk.uv_box(body, 1 / 60.0)
    objs.append(body)
    well = pk.box("_well", KW - 27, 5 * U + 8, 1.0, loc=(0, 0, 0)); well.rotation_euler = (slope, 0, 0)
    well.location = (0, cy - math.sin(slope) * (-6.2), zc + math.cos(slope) * (-6.2)); pk.apply_xform(well)
    pk.assign(well, M["brown"]); pk.uv_box(well, 1 / 60.0); objs.append(well)
    # keycaps on the slope
    R = Matrix.Rotation(slope, 4, 'X')
    cache = {}
    caps = []
    for (x, y, wu, lg, g) in keys:
        row = int(round((2 * U - y) / U))
        key_ = (wu, row)
        if key_ not in cache:
            cache[key_] = keycap(wu, row)
        ob = pk.new_obj("_cap", cache[key_].data.copy())
        ob.data.transform(Matrix.Translation((x, y, 0)))
        pk.uv_const(ob, 0.002, 0.002)
        ext = (-KW / 2, -KW / 4, KW / 2, KW / 4)
        pk.uv_planar(ob, ext, faces=lambda p: p.normal.z > 0.5)
        if g:
            me = ob.data; uv = me.uv_layers["UVMap"].data
            for p in me.polygons:
                if p.normal.z <= 0.5:
                    for li in p.loop_indices:
                        uv[li].uv = ((x - ext[0]) / KW, (y - ext[1]) / (KW / 2) + 0.0)
        ob.data.transform(Matrix.Translation((0, cy, zc - 5.2 / math.cos(slope) * 0 - 5.4)) @ R @ Matrix.Translation((0, 0, 0)))
        ob.data.transform(Matrix.Translation((0, 0, 0)))
        caps.append(ob)
    for tmp in cache.values():
        pk.remove(tmp)
    kc = pk.join("_caps", caps)
    # shift caps so they sit on the well floor
    kc.data.transform(Matrix.Translation((0, -math.sin(slope) * 0.0, 0.0)))
    pk.assign(kc, m_keys)
    objs.append(kc)
    # feet + cable stub + status LEDs
    for sx in (-1, 1):
        for sy in (-1, 1):
            f = pk.cyl("_ft", 7, 2.0, loc=(sx * (KW / 2 - 30), sy * (KD / 2 - 22), -1.0), segs=20, bevel=0.5); pk.apply_xform(f)
            pk.assign(f, M["brown"]); pk.uv_const(f); objs.append(f)
    cable = pk.sweep("_cable", pk.fillet_path([(-150, KD / 2 - 2, 20), (-150, KD / 2 + 18, 20), (-150, KD / 2 + 30, 6), (-150, KD / 2 + 52, 3)], 8, 5), 3.2, segs=10)
    pk.assign(cable, M["grey"]); pk.uv_const(cable); objs.append(cable)
    kb = pk.join("keyboard", objs)
    kb.data.transform(Matrix.Translation((0, KY, 2.0)))
    pk.shade(kb, 42)
    return kb


def build_monitor(M, m_badge):
    y0 = FY + 10.0                    # bezel front plane
    objs = []
    n = pk.seg(8, 4)
    secs = [pk.rsec_y(MW, MH, 16, y0 + 8, n, 0, MCZ), pk.rsec_y(MW, MH, 16, y0 + 62, n, 0, MCZ),
            pk.rsec_y(MW - 14, MH - 12, 16, y0 + 72, n, 0, MCZ), pk.rsec_y(MW - 54, MH - 46, 18, y0 + 200, n, 0, MCZ + 2),
            pk.rsec_y(MW - 128, MH - 104, 20, y0 + 305, n, 0, MCZ + 2), pk.rsec_y(MW - 150, MH - 124, 22, y0 + 328, n, 0, MCZ + 2),
            pk.rsec_y(MW - 190, MH - 160, 24, y0 + MD, n, 0, MCZ + 2)]
    hous = pk.loft("_hous", secs, cap=(False, True))
    # top + side vent slots (real openings)
    cutters = []
    for i in range(16):
        c = pk.box("_v", 150, 5.0, 60, loc=(0, y0 + 96 + i * 12.0, MCZ + MH / 2 - 8)); pk.apply_xform(c); cutters.append(c)
    for sx in (-1, 1):
        for i in range(9):
            c = pk.box("_v", 60, 5.0, 96, loc=(sx * (MW / 2 - 14), y0 + 110 + i * 12.0, MCZ + 6)); pk.apply_xform(c); cutters.append(c)
    cutter = pk.join("_vc", cutters)
    pk.boolean(hous, cutter)
    pk.clean(hous, 1e-4)
    pk.assign(hous, M["beige"]); objs.append(hous)
    inner = pk.loft("_inner", [pk.rsec_y(MW - 30, MH - 30, 12, y0 + 80, 4, 0, MCZ), pk.rsec_y(MW - 150, MH - 130, 16, y0 + 320, 4, 0, MCZ)], cap=(True, True))
    pk.assign(inner, M["brown"]); objs.append(inner)
    # bezel: front frame + funnel down to the tube
    bez = pk.prism_xz("_bez", pk.rrect(MW, MH, 16, n, 0, MCZ), y0, y0 + 9, holes=[pk.rrect(SCR_W + 22, SCR_H + 22, 20, n, 0, MCZ + 8)[::-1]], bevel=2.5, segs=3)
    pk.assign(bez, M["beige"]); objs.append(bez)
    fun = pk.loft("_fun", [pk.rsec_y(SCR_W + 22, SCR_H + 22, 20, y0 + 1.0, n, 0, MCZ + 8), pk.rsec_y(SCR_W + 4, SCR_H + 4, 15, y0 + 17, n, 0, MCZ + 8),
                           pk.rsec_y(SCR_W - 4, SCR_H - 4, 13, y0 + 20, n, 0, MCZ + 8)], cap=False)
    # make sure the funnel faces the viewer (normals towards the tube axis)
    me = fun.data
    p0 = me.polygons[0]
    if (Vector((0, p0.center.y, MCZ + 8)) - p0.center).dot(p0.normal) < 0:
        pk.flip(fun)
    pk.assign(fun, M["beige_dark"]); objs.append(fun)
    # control strip under the tube: badge, knobs, power button, LED
    badge = pk.box("_badge", 64, 1.6, 15, loc=(-128, y0 - 0.5, MCZ - MH / 2 + 22), bevel=0.4, segs=1); pk.apply_xform(badge)
    pk.assign(badge, m_badge); pk.uv_const(badge, 0.02, 0.5)
    pk.uv_planar(badge, (-160, MCZ - MH / 2 + 14.5, -96, MCZ - MH / 2 + 29.5), axis='Y', faces=lambda p: p.normal.y < -0.9)
    objs.append(badge)
    for i in range(2):
        kn = pk.lathe("_kn", [(0, 9), (7.0, 9), (8.2, 8), (8.6, 0), (9.6, 0), (9.6, -1.5), (0, -1.5)], segs=28)
        kn.data.transform(Matrix.Translation((88 + i * 30, y0, MCZ - MH / 2 + 22)) @ Matrix.Rotation(math.pi / 2, 4, 'X'))
        pk.assign(kn, M["beige_dark"]); objs.append(kn)
    pwr = pk.box("_pw", 22, 5, 12, loc=(150, y0 - 1.5, MCZ - MH / 2 + 22), bevel=1.2, segs=2); pk.apply_xform(pwr); pk.assign(pwr, M["beige_light"]); objs.append(pwr)
    led = pk.box("_led", 5, 1.6, 3, loc=(60, y0 - 0.3, MCZ - MH / 2 + 22), bevel=0.5, segs=1); pk.apply_xform(led)
    pk.assign(led, pk.material("retro_led_green", pk.hexc("#59E06A"), rough=0.3, emission=pk.hexc("#59E06A"), emit_strength=2.0)); objs.append(led)
    # tilt/swivel pedestal
    neck = pk.lathe("_neck", [(0, MZ + 14), (92, MZ + 14), (96, MZ + 6), (86, MZ - 14), (70, MZ - 30), (0, MZ - 30)], segs=48)
    neck.data.transform(Matrix.Translation((0, 10, 0)))
    pk.assign(neck, M["beige_dark"]); objs.append(neck)
    base = pk.prism("_mb", pk.rrect(270, 250, 26, n, 0, 10), 16, z0=CH, bevel=3.0, segs=3, taper=0.95)
    pk.assign(base, M["beige"]); objs.append(base)
    for o in objs:
        if not o.data.uv_layers:
            pk.uv_box(o, 1 / 60.0)
    mon = pk.join("monitor", objs)
    pk.shade(mon, 40)

    # CRT glass: spherical bulge, UV 0..1 over the picture area
    nu, nv = pk.seg(28, 12), pk.seg(22, 10)
    P = []
    for i in range(nu + 1):
        u = -1 + 2 * i / nu
        row = []
        for j in range(nv + 1):
            v = -1 + 2 * j / nv
            row.append((u * SCR_W / 2, y0 + 19.0 - 11.0 * (1 - 0.5 * (u * u + v * v)), MCZ + 8 + v * SCR_H / 2))
        P.append(row)
    scr = pk.grid_mesh("screen", P)
    if scr.data.polygons[0].normal.y > 0:
        pk.flip(scr)
    pk.uv_planar(scr, (-SCR_W / 2, MCZ + 8 - SCR_H / 2, SCR_W / 2, MCZ + 8 + SCR_H / 2), axis='Y')
    glass = pk.material("screen_glass", (0.03, 0.045, 0.04, 1), metal=0.0, rough=0.08, emission=(0.0, 0.0, 0.0), emit_strength=1.0, coat=0.6, coat_rough=0.03)
    pk.assign(scr, glass)
    pk.shade(scr, 80)
    return mon, scr


def build_case(M, m_badge):
    objs = []
    body = pk.box("_body", CW, CD, CH - 8, loc=(0, 0, 8 + (CH - 8) / 2), bevel=2.5, segs=3, vbevel=7.0)
    pk.apply_xform(body)
    cutters = []
    for sx in (-1, 1):
        for i in range(12):
            c = pk.box("_v", 30, 60, 3.6, loc=(sx * CW / 2, 60, 40 + i * 7.5)); pk.apply_xform(c); cutters.append(c)
    # drive bay openings
    for cx in (25.0, 173.0):
        c = pk.box("_bay", 147.0, 60, 84.0, loc=(cx, FY, 80.0)); pk.apply_xform(c); cutters.append(c)
    pk.boolean(body, pk.join("_cut", cutters))
    pk.clean(body, 1e-4)
    pk.assign(body, M["beige"]); objs.append(body)
    inner = pk.box("_in", CW - 24, CD - 60, CH - 30, loc=(0, 20, 8 + (CH - 8) / 2)); pk.apply_xform(inner); pk.assign(inner, M["brown"]); objs.append(inner)
    # front fascia: darker recessed band on the left with ribs, badge, power switch, LEDs
    fas = pk.prism_xz("_fas", pk.rrect(182, 112, 5, 4, -150, 78), FY - 2.2, FY + 0.5, bevel=0.8, segs=2)
    pk.assign(fas, M["beige_dark"]); objs.append(fas)
    for i in range(11):
        rib = pk.box("_rib", 168, 3.0, 3.4, loc=(-150, FY - 2.8, 30 + i * 6.2), bevel=0.9, segs=2); pk.apply_xform(rib)
        pk.assign(rib, M["beige"]); objs.append(rib)
    badge = pk.box("_badge", 80, 1.6, 20, loc=(-196, FY - 3.0, 116), bevel=0.4, segs=1); pk.apply_xform(badge)
    pk.assign(badge, m_badge); pk.uv_const(badge, 0.02, 0.5)
    pk.uv_planar(badge, (-236, 106, -156, 126), axis='Y', faces=lambda p: p.normal.y < -0.9); objs.append(badge)
    sw_base = pk.box("_swb", 30, 3.0, 22, loc=(-96, FY - 3.0, 116), bevel=0.8, segs=2); pk.apply_xform(sw_base); pk.assign(sw_base, M["brown"]); objs.append(sw_base)
    sw = pk.box("_sw", 22, 8.0, 14, loc=(-96, FY - 6.0, 116), bevel=1.5, segs=3); sw.rotation_euler = (math.radians(-12), 0, 0); pk.apply_xform(sw)
    pk.assign(sw, pk.material("retro_switch_red", pk.hexc("#C8452B"), rough=0.4)); objs.append(sw)
    for i, col in enumerate(("#59E06A", "#FFC400")):
        led = pk.box("_led", 6, 1.5, 3, loc=(-136 + i * 12, FY - 3.2, 116), bevel=0.5, segs=1); pk.apply_xform(led)
        pk.assign(led, pk.material("retro_led_" + col.lstrip("#"), pk.hexc(col), rough=0.3, emission=pk.hexc(col), emit_strength=2.0)); objs.append(led)
    # lid seam + feet
    seam = pk.box("_seam", CW + 0.6, CD + 0.6, 1.2, loc=(0, 0, 22)); pk.apply_xform(seam); pk.assign(seam, M["beige_dark"]); objs.append(seam)
    for sx in (-1, 1):
        for sy in (-1, 1):
            f = pk.cyl("_ft", 14, 8.5, loc=(sx * (CW / 2 - 46), sy * (CD / 2 - 46), 4.2), segs=24, bevel=1.5); pk.apply_xform(f)
            pk.assign(f, M["brown"]); objs.append(f)
    for o in objs:
        if not o.data.uv_layers:
            pk.uv_box(o, 1 / 60.0)
    case = pk.join("case", objs)
    pk.shade(case, 40)
    return case


def build_drive(M):
    objs = []
    face = pk.box("_face", 146.0, 6.0, 83.0, loc=(0, -1.0, 0), bevel=1.2, segs=2); pk.apply_xform(face)
    slot = pk.box("_slot", 134.0, 30, 5.0, loc=(0, 0, 4.0)); pk.apply_xform(slot)
    notch = pk.cyl("_notch", 13.0, 30, loc=(0, 0, 4.0), segs=28, axis='Y'); pk.apply_xform(notch)
    recess = pk.box("_rec", 138.0, 5.0, 40.0, loc=(0, -4.0, 4.0), bevel=0.0); pk.apply_xform(recess)
    for c_ in (recess, slot, notch):
        pk.boolean(face, c_)
    pk.clean(face, 1e-4)
    pk.assign(face, M["brown"]); objs.append(face)
    body = pk.box("_dbody", 144.0, 56.0, 81.0, loc=(0, 30.0, 0)); pk.apply_xform(body)
    pk.assign(body, pk.material("retro_drive_metal", (0.45, 0.46, 0.47, 1), metal=1.0, rough=0.5)); objs.append(body)
    dark = pk.box("_ddark", 133.0, 2.0, 4.6, loc=(0, 8.0, 4.0)); pk.apply_xform(dark); pk.assign(dark, pk.material("retro_cavity", (0.01, 0.01, 0.01, 1), rough=0.7)); objs.append(dark)
    # latch lever: pivot + handle, closed (vertical across the slot)
    piv = pk.cyl("_piv", 8.0, 6.0, loc=(0, -5.0, 4.0), segs=24, bevel=1.0, axis='Y'); pk.apply_xform(piv); pk.assign(piv, M["grey"]); objs.append(piv)
    lev = pk.box("_lev", 11.0, 9.0, 44.0, loc=(0, -8.5, -6.0), bevel=2.2, segs=3); pk.apply_xform(lev); pk.assign(lev, M["grey"]); objs.append(lev)
    led = pk.box("_dled", 9.0, 2.0, 4.0, loc=(-54.0, -4.2, -27.0), bevel=0.8, segs=1); pk.apply_xform(led)
    pk.assign(led, pk.material("retro_led_red", pk.hexc("#E0412B"), rough=0.3, emission=pk.hexc("#E0412B"), emit_strength=1.5)); objs.append(led)
    lab = pk.box("_dlab", 30.0, 0.6, 7.0, loc=(46.0, -4.2, -30.0)); pk.apply_xform(lab); pk.assign(lab, M["grey"]); objs.append(lab)
    for o in objs:
        pk.uv_box(o, 1 / 60.0)
    d = pk.join("floppy_drive", objs)
    pk.shade(d, 40)
    return d


def build(lod):
    rng = np.random.default_rng(SEED)
    M = tex_plastic(rng)
    keys = key_layout()
    m_keys = tex_keys(rng, keys)
    m_badge = tex_badge(rng)

    mon, scr = build_monitor(M, m_badge)
    pk.part(mon, 1, "CRT 映像管螢幕", "CRT monitor", (0, 0, 150))
    pk.part(scr, 2, "螢幕玻璃（映像管面）", "CRT screen glass", (0, -150, 150))
    case = build_case(M, m_badge)
    pk.part(case, 3, "主機外殼", "System unit case", (0, 0, 0))
    dr = pk.empty("drives")
    d = build_drive(M)
    d.name = "floppy_drive"; d.parent = dr; d.location = (25.0, FY, 80.0)
    pk.inst(d, (173.0, FY, 80.0), parent=dr, name="floppy_drive")
    pk.part(dr, 4, "5.25 吋軟碟機 ×2", "5.25-inch floppy drives x2", (0, -110, 0))
    kb = build_keyboard(M, keys, m_keys)
    pk.part(kb, 5, "鍵盤", "Keyboard", (0, -170, 0))
    return {}


VIEWS = {
    "beauty": dict(az=-30, el=20),
    "exploded": dict(az=-38, el=22, explode=1.0),
    "material": dict(az=-24, el=36, target=(0.02, 0.05, 0.36), dist=0.5),
    "back": dict(az=150, el=22),
}

if __name__ == "__main__":
    pk.run_model(
        "retro_pc", build, title_zh="1980 年代米色桌上型電腦", category="retro", script_file=os.path.abspath(__file__), views=VIEWS,
        seed=SEED, ao={"monitor": 1024, "case": 1024, "keyboard": 2048},
        allow_overlap=[["monitor", "screen"], ["monitor", "case"], ["case", "drives"]],
        notes={"axes": "front faces +Z, Y up", "screen": "node `screen` uses material `screen_glass` (emission black by default; set emissive / emissiveMap to light it). "
                                                          "Its UV0 spans 0..1 across the picture area."},
    )
