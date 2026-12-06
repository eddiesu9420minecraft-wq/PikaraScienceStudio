# -*- coding: utf-8 -*-
"""ram_dimm — DDR5 UDIMM with two-piece heat spreader (original, procedural).

Parts: pcb, chips, pmic, heatspreader_L (front, glTF +Z), heatspreader_R (back), label.
Authoring: mm, module stands on its contact edge (X = length, Z = height, Y = thickness).
"""
import os
import sys
import math
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pk_common as pk
import pk_parts as pp
import bpy

SEED = 21
L, H, T = 133.35, 31.25, 1.27
HX = L / 2
NOTCH_X = -4.6            # DDR5 key: off-centre
CHIP_W, CHIP_H, CHIP_T = 10.0, 11.0, 1.15
CHIP_X = [-58.5, -46.5, -34.5, -22.5, 16.0, 28.0, 40.0, 52.0]
CHIP_Z = 14.5
PLATE_Y = T / 2 + CHIP_T + 0.5       # inner face of the spreader plates


def outline():
    p = []
    ch = 0.6
    p += [(-HX, ch), (-HX + ch, 0)]
    # key notch
    nw, nd = 0.9, 3.4
    p += [(NOTCH_X - nw - 0.3, 0), (NOTCH_X - nw, 0.3)]
    p += [(NOTCH_X - nw * math.cos(a), nd - nw + nw * math.sin(a)) for a in np.linspace(0, math.pi, 9)]
    p += [(NOTCH_X + nw, 0.3), (NOTCH_X + nw + 0.3, 0)]
    p += [(HX - ch, 0), (HX, ch)]
    # right edge with two latch notches
    for zc in (9.5, 22.0):
        p += [(HX - 1.3 + 1.3 * math.cos(a), zc + 1.3 * math.sin(a)) for a in np.linspace(-math.pi / 2, -3 * math.pi / 2, 9)][::1]
    p += [(HX, H - 0.8), (HX - 0.8, H), (-HX + 0.8, H), (-HX, H - 0.8)]
    for zc in (22.0, 9.5):
        p += [(-HX + 1.3 - 1.3 * math.cos(a), zc - 1.3 * math.sin(a)) for a in np.linspace(-math.pi / 2, -3 * math.pi / 2, 9)]
    return p


def tex_pcb(rng, front=True):
    w, h = pk.texsize(2048), pk.texsize(512)
    cv = pk.Canvas(w, h, (-HX - 0.5, -1.0, HX + 0.5, -1.0 + (L + 1.0) / 4.0))
    copper = cv.new(); gold = cv.new(); silk = cv.new(); hole = cv.new()
    pp.gold_fingers(cv, gold, -HX + 2.2, HX - 2.2, 0.35, 3.3, 0.85, 0.58, skip=[(NOTCH_X - 1.9, NOTCH_X + 1.9)])
    keep = []
    if front:
        for x in CHIP_X:
            keep.append((x - CHIP_W / 2, CHIP_Z - CHIP_H / 2, x + CHIP_W / 2, CHIP_Z + CHIP_H / 2))
            # fan-out from each DRAM down to the fingers
            n = 10
            pts = [(x, CHIP_Z - CHIP_H / 2 - 0.2), (x, 6.6), (x + 1.4 * (1 if x < 0 else -1), 5.2), (x + 1.4 * (1 if x < 0 else -1), 3.4)]
            pk.bus(cv, copper, pts, n, 0.55, 0.2)
            # BGA lands (visible only if a chip is removed)
            for i in range(10):
                for j in range(12):
                    cv.disc(gold, x - 3.6 + i * 0.8, CHIP_Z - 4.4 + j * 0.8, 0.2, 0.9)
            cv.rect(silk, x - CHIP_W / 2 - 0.35, CHIP_Z - CHIP_H / 2 - 0.35, x + CHIP_W / 2 + 0.35, CHIP_Z + CHIP_H / 2 + 0.35, 1.0)
            cv.rect(silk, x - CHIP_W / 2 - 0.2, CHIP_Z - CHIP_H / 2 - 0.2, x + CHIP_W / 2 + 0.2, CHIP_Z + CHIP_H / 2 + 0.2, 0.0, mode="set")
        for i, x in enumerate(CHIP_X):
            cv.text(silk, "U%d" % (i + 1), x - CHIP_W / 2 + 1.0, CHIP_Z + CHIP_H / 2 + 1.3, 0.9)
        # address/command bus daisy chain along the top
        pk.bus(cv, copper, [(-62, 23.6), (-12, 23.6), (-9, 26.6), (9, 26.6), (12, 23.6), (57, 23.6)], 9, 0.42, 0.18)
        cv.text(silk, "PIKARA SCIENCE  DDR5 UDIMM  PC5-48000  1Rx8", -30, 29.3, 1.0)
        cv.text(silk, "PD5-32G60  REV 1.2", 38, 29.3, 1.0)
    else:
        for x in np.linspace(-56, 56, 15):
            pts = [(x, 26), (x, 9), (x + 1.2, 7.8), (x + 1.2, 3.4)]
            pk.bus(cv, copper, pts, 6, 0.5, 0.2)
        pk.bus(cv, copper, [(-62, 27.6), (62, 27.6)], 5, 0.5, 0.2)
        cv.text(silk, "PIKARA SCIENCE", -44, 29.6, 1.0)
        cv.text(silk, "MADE IN TAIWAN   94V-0", 40, 29.6, 0.9)
    pp.trace_field(cv, copper, hole, rng, (-HX + 3, 5.5, HX - 3, H - 3.5), n=60, pitch=0.42, width=0.17, via_r=0.26, keepouts=keep)
    cv.rect(copper, -HX, -1, HX, 4.2, 0.0, mode="erase")
    ao = None
    if front:
        ao = pk.contact_ao(cv, keep + [(-9, 8, 11, 22)], 1.2, 0.5)
    base, nrm, orm = pk.pcb_maps(cv, copper, silk, gold, hole, ao, mask_col="#0A0C0F", copper_col="#1B222B", rng=rng, rough_mask=0.42)
    return pk.tex_material("ram_pcb_front" if front else "ram_pcb_back", base, nrm, orm, orm_has_ao=True, color=(0.02, 0.02, 0.025, 1))


def tex_brushed(rng):
    n = pk.texsize(1024)
    nrm, orm = pk.brushed_maps(n, rng, "x", strength=0.7, rough=0.36, rough_var=0.14, streak=260)
    nfile = pk.save_tex("ram_brushed_normal", nrm, "jpg", 92)
    ofile = pk.save_tex("ram_brushed_orm", orm, "png")
    black = pk.material("ram_alu_black", (0.085, 0.09, 0.10, 1), metal=0.9, rough=0.36, normal=nfile, orm=ofile, nstrength=0.8)
    yellow = pk.material("ram_alu_yellow", pk.hexc("#FFC400"), metal=1.0, rough=0.36, normal=nfile, orm=ofile, nstrength=0.8)
    silver = pk.material("ram_alu_silver", (0.75, 0.76, 0.78, 1), metal=1.0, rough=0.36, normal=nfile, orm=ofile, nstrength=0.8)
    return black, yellow, silver


def tex_logo(rng):
    w, h = pk.texsize(1024), pk.texsize(256)
    cv = pk.Canvas(w, h, (-28, -7, 28, 7))
    t = cv.new()
    cv.text(t, "PIKARA", -10, 0.4, 5.2, bold=True)
    cv.text(t, "DDR5", 14.5, 2.2, 2.6, bold=True)
    cv.text(t, "6000 CL30", 15.2, -2.6, 1.9)
    cv.rect(t, 3.4, -4.6, 3.9, 4.6, 1.0)
    base = np.zeros((h, w, 3), np.float32) + np.array([0.03, 0.032, 0.036], np.float32)
    base = pk.comp(base, pk.hexrgb("#FFC400"), t)
    nrm = pk.normal_from_height(pk.blur(t, 1.0) * 1.5, 1.5)
    rough = 0.32 + t * 0.15
    orm = np.stack([np.ones_like(rough), rough, 1.0 - t * 0.6], axis=2)
    return pk.tex_material("ram_logo_panel", base, nrm, orm, color=(0.03, 0.03, 0.035, 1), metal=1.0, rough=0.3)


def tex_label(rng):
    w, h = pk.texsize(1024), pk.texsize(256)
    cv = pk.Canvas(w, h, (-36, -9, 36, 9))
    k = cv.new()
    cv.text(k, "PIKARA  DDR5-6000  32GB", -12, 5.0, 2.5, bold=True)
    cv.text(k, "PD5-32G60C30   CL30-38-38-96   1.35V", -10.5, 0.8, 1.7)
    cv.text(k, "S/N PK2611A00428   MADE IN TAIWAN", -11.5, -3.2, 1.5)
    cv.text(k, "警告：拆除標籤即失去保固", -15.5, -6.6, 1.3)
    x = 18.0
    while x < 34:
        bw = float(rng.choice([0.25, 0.25, 0.5, 0.75]))
        cv.rect(k, x, -6.5, x + bw, 5.5, 1.0)
        x += bw + float(rng.choice([0.25, 0.5, 0.25]))
    base = np.zeros((h, w, 3), np.float32) + np.array([0.93, 0.93, 0.90], np.float32)
    band = cv.new(); cv.rect(band, -36, 7.4, 36, 9, 1.0)
    base = pk.comp(base, pk.hexrgb("#FFC400"), band)
    base = pk.comp(base, (0.06, 0.06, 0.07), k)
    rough = np.full((h, w), 0.55, np.float32)
    orm = np.stack([np.ones_like(rough), rough, np.zeros_like(rough)], axis=2)
    return pk.tex_material("ram_label", base, None, orm, color=(0.9, 0.9, 0.88, 1), rough=0.55)


def spreader(side, mats, m_logo):
    """side = -1 front (-Y), +1 back (+Y)."""
    black, yellow, silver = mats
    s = side
    nm = "L" if s < 0 else "R"

    def yr(a, b):   # distances from the PCB centre plane -> ordered y range on this side
        return (min(s * a, s * b), max(s * a, s * b))
    objs = []
    top = 40.0
    # main plate with angular lower edge cut-outs
    plate = [(-HX + 0.6, 6.0), (-HX + 3.5, 4.6), (-20, 4.6), (-17, 6.4), (17, 6.4), (20, 4.6), (HX - 3.5, 4.6), (HX - 0.6, 6.0),
             (HX - 0.6, 30.0), (HX - 4.0, 34.6), (-HX + 4.0, 34.6), (-HX + 0.6, 30.0)]
    y0, y1 = yr(PLATE_Y, PLATE_Y + 1.0)
    o = pk.prism_xz("_pl", plate, y0, y1, bevel=0.22, segs=3); pk.assign(o, black); objs.append(o)
    # top bar bridging over the PCB edge + comb fins
    comb = [(-HX + 4.0, 33.4), (HX - 4.0, 33.4), (HX - 6.5, 36.8)]
    nt = 34
    x_hi, x_lo = HX - 8.0, -HX + 8.0
    pitch = (x_hi - x_lo) / nt
    for i in range(nt):
        xa = x_hi - i * pitch
        tip = top - 1.6 * abs((i + 0.5) / nt - 0.5) * 2
        comb += [(xa, 36.8), (xa - 0.35, tip), (xa - pitch + 1.55, tip), (xa - pitch + 1.2, 36.8)]
    comb += [(-HX + 6.5, 36.8)]
    y0, y1 = yr(0.06, PLATE_Y + 1.0)
    o = pk.prism_xz("_cb", comb, y0, y1, bevel=0.2, segs=2); pk.assign(o, black); objs.append(o)
    # raised centre panel (logo on the front, plain on the back)
    panel = [(-30, 10.2), (27, 10.2), (30.5, 13.7), (30.5, 27.0), (27, 30.5), (-27, 30.5), (-30.5, 27.0), (-30.5, 13.7)][::1]
    y0, y1 = yr(PLATE_Y + 0.95, PLATE_Y + 1.75)
    o = pk.prism_xz("_pn", panel, y0, y1, bevel=0.3, segs=2)
    if s < 0:
        pk.assign_faces(o, [m_logo, black], lambda p: 0 if p.normal.y < -0.9 else 1)
        pk.uv_const(o, 0.01, 0.01)
        pk.uv_planar(o, (-28, 13.35, 28, 27.35), axis='Y', faces=lambda p: p.normal.y < -0.9)
    else:
        pk.assign(o, black)
    objs.append(o)
    # yellow accent wedges + silver chamfer strips at both ends
    for sx in (-1, 1):
        wedge = [(sx * 34.0, 11.0), (sx * 47.0, 11.0), (sx * 53.0, 17.0), (sx * 40.0, 17.0)]
        if sx < 0:
            wedge = wedge[::-1]
        y0, y1 = yr(PLATE_Y + 0.95, PLATE_Y + 1.45)
        o = pk.prism_xz("_wd", wedge, y0, y1, bevel=0.15, segs=1); pk.assign(o, yellow); objs.append(o)
        strip = [(sx * 38.0, 21.0), (sx * 58.0, 21.0), (sx * 61.0, 24.0), (sx * 61.0, 27.5), (sx * 58.5, 30.0), (sx * 38.0, 30.0), (sx * 35.5, 27.5), (sx * 35.5, 23.5)]
        if sx < 0:
            strip = strip[::-1]
        y0, y1 = yr(PLATE_Y + 0.95, PLATE_Y + 1.35)
        o = pk.prism_xz("_st", strip, y0, y1, bevel=0.15, segs=1); pk.assign(o, black); objs.append(o)
        # machined slots (inset grooves rendered as thin silver bars)
        for k in range(5):
            xa = sx * (41.0 + k * 3.6)
            sl = [(xa - 0.9, 22.6), (xa + 0.9, 22.6), (xa + 0.9, 28.4), (xa - 0.9, 28.4)]
            y0, y1 = yr(PLATE_Y + 1.3, PLATE_Y + 1.5)
            o = pk.prism_xz("_sl", sl, y0, y1, bevel=0.08, segs=1); pk.assign(o, silver); objs.append(o)
    for o in objs:
        if not o.data.uv_layers:
            pk.uv_box(o, 1 / 40.0)
        elif o.data.materials[0] == m_logo:
            pass
    # thermal pad strip between plate and DRAM
    pad_m = pk.material("ram_thermal_pad", (0.16, 0.17, 0.19, 1), metal=0.0, rough=0.85)
    y0, y1 = yr(T / 2 + (CHIP_T if s < 0 else 0.05) + 0.02, PLATE_Y + 0.02)
    padp = pk.prism_xz("_tp", pk.rrect(124, 13, 1.0, 3, 0, CHIP_Z), y0, y1, bevel=0.1, segs=1)
    pk.assign(padp, pad_m); pk.uv_box(padp, 1 / 40.0); objs.append(padp)
    ob = pk.join("heatspreader_" + nm, objs)
    pk.clean(ob, 1e-5)
    pk.shade(ob, 35)
    return ob


def build(lod):
    rng = np.random.default_rng(SEED)
    m_front = tex_pcb(rng, True)
    m_back = tex_pcb(rng, False)
    mats = tex_brushed(rng)
    m_logo = tex_logo(rng)
    m_label = tex_label(rng)
    m_edge = pk.material("ram_pcb_edge", "#2A2620", rough=0.6)

    pcb = pk.prism_xz("pcb", outline(), -T / 2, T / 2, bevel=0.08, segs=1)
    pk.assign_faces(pcb, [m_front, m_back, m_edge], lambda p: 0 if p.normal.y < -0.9 else (1 if p.normal.y > 0.9 else 2))
    ext = (-HX - 0.5, -1.0, HX + 0.5, -1.0 + (L + 1.0) / 4.0)
    pk.uv_const(pcb, 0.5, 0.99)
    pk.uv_planar(pcb, ext, axis='Y', faces=lambda p: p.normal.y < -0.9)
    pk.uv_planar(pcb, ext, axis='Y', faces=lambda p: p.normal.y > 0.9, flip_u=True)
    pk.shade(pcb, 30)
    pk.part(pcb, 5, "印刷電路板與金手指", "PCB with gold contact fingers", (0, 0, 0))

    # DRAM packages (shared mesh, 8 instances). Built lying flat then stood up against the front face.
    m_mark = pp.chip_marking("ram_dram_marking", CHIP_W, CHIP_H, ["PIKARA", "PD5G16A-60", "2611 TW A4"], res=512)
    chip = pp.ic("dram", CHIP_W, CHIP_H, CHIP_T, m_mark, lead="bga")
    from mathutils import Matrix
    chip.data.transform(Matrix.Rotation(math.pi / 2, 4, 'X'))      # top faces -Y
    chips = pk.empty("chips")
    pp.scatter(chip, [(x, -T / 2, CHIP_Z) for x in CHIP_X], chips, name="dram")
    pk.part(chips, 3, "DRAM 記憶體顆粒 ×8", "DRAM packages x8", (0, -20, 0))

    # PMIC group in the centre
    objs = []
    mk = pp.chip_marking("ram_pmic_marking", 5, 5, ["PK", "5100"], res=256, seed=4)
    o = pp.ic("_pm", 5, 5, 0.9, mk, lead="qfn"); o.location = (-3.5, 0, 0); objs.append(o)
    mk2 = pp.chip_marking("ram_spd_marking", 3, 2, ["SPD5"], res=256, seed=6)
    o = pp.ic("_spd", 3, 2, 0.75, mk2, lead="qfn"); o.location = (7.5, -6.5, 0); objs.append(o)
    for i, (x, y) in enumerate(((3.6, 4.0), (3.6, -1.0), (8.6, 1.5))):
        o = pp.choke("_ind%d" % i, 4.0, 2.4, "1R0"); o.location = (x, y, 0); objs.append(o)
    for i in range(6):
        o = pp.mlcc("_c%d" % i, 1.6, 0.8, 0.8); o.location = (-6.5 + i * 1.3, -4.6, 0); o.rotation_euler = (0, 0, math.pi / 2); objs.append(o)
    for i in range(4):
        o = pp.mlcc("_d%d" % i, 2.0, 1.25, 1.0); o.location = (-7.6, 5.0 - i * 0.0, 0); o.location.x += i * 2.4; o.location.y = 5.6; objs.append(o)
    for o in objs:
        pk.apply_xform(o)
    pmic = pk.join("pmic", objs)
    pmic.data.transform(Matrix.Translation((1.0, -T / 2, 15.0)) @ Matrix.Rotation(math.pi / 2, 4, 'X'))
    pk.part(pmic, 4, "電源管理晶片 (PMIC) 與 SPD Hub", "PMIC, inductors and SPD hub", (0, -40, 0))

    hl = spreader(-1, mats, m_logo)
    pk.part(hl, 1, "散熱片（正面）", "Heat spreader (front)", (0, -66, 0))
    hr = spreader(1, mats, m_logo)
    pk.part(hr, 2, "散熱片（背面）", "Heat spreader (back)", (0, 30, 0))

    lab = pk.prism_xz("label", pk.rrect(72, 18, 1.2, 3, 0, 20.4), PLATE_Y + 1.74, PLATE_Y + 1.86, bevel=0.0)
    pk.assign_faces(lab, [m_label, m_label], lambda p: 0)
    pk.uv_const(lab, 0.5, 0.5)
    pk.uv_planar(lab, (-36, 11.4, 36, 29.4), axis='Y', faces=lambda p: p.normal.y > 0.9, flip_u=True)
    pk.part(lab, 6, "規格標籤", "Specification label", (0, 46, 0))
    return {}


VIEWS = {
    "beauty": dict(az=-28, el=18),
    "exploded": dict(az=-58, el=26, explode=1.0),
    "material": dict(az=-24, el=14, target=(0.27, 0.19, 0.03), dist=0.62),
    "back": dict(az=152, el=18),
}

if __name__ == "__main__":
    pk.run_model(
        "ram_dimm", build, title_zh="DDR5 記憶體模組", category="hardware", script_file=os.path.abspath(__file__), views=VIEWS,
        seed=SEED, ao={"heatspreader_L": 1024, "heatspreader_R": 1024},
        allow_overlap=[["pcb", "heatspreader_L"], ["pcb", "heatspreader_R"], ["chips", "heatspreader_L"], ["pmic", "heatspreader_L"],
                       ["heatspreader_L", "heatspreader_R"], ["label", "heatspreader_R"], ["pcb", "chips"], ["pcb", "pmic"]],
        notes={"axes": "stands on its contact edge: X = length, Y = height, Z = thickness; heatspreader_L faces +Z (front), label on -Z"},
    )
