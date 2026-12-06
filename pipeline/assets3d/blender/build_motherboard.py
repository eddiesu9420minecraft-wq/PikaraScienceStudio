# -*- coding: utf-8 -*-
"""motherboard — ATX desktop board (original, procedural; generic layout, no real product copied).

Parts: pcb, cpu_socket (child: ilm), dimm_slots, pcie_slots, vrm_heatsinks, chokes_caps, chipset_heatsink,
m2_slot (child: ssd), io_shield_ports, atx24, eps8, sata_ports, battery, fan_headers, misc_components.
Authoring: mm, board lies flat. X = width (244), Y = height (305, rear IO at -X / +Y corner), Z up.
"""
import os
import sys
import math
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pk_common as pk
import pk_parts as pp
import bpy
import bmesh
from mathutils import Matrix, Vector

SEED = 41
BW, BH, BT = 244.0, 305.0, 1.6
X0, X1, Y0, Y1 = -BW / 2, BW / 2, -BH / 2, BH / 2
Z = BT
E = 156.0                               # square texture half-extent
SOCK = (-20.0, 70.0)
SOCK_FLOOR = 1.3
DIMM_X = [28.0, 37.5, 47.0, 56.5]
DIMM_Y, DIMM_L = 62.0, 142.0
DIMM_KEY = -4.6                         # matches ram_dimm notch after +90 deg yaw
PCIE16 = (-78.0, -22.0)                 # start (x), centre line (y)
PCIE1 = (-78.0, -62.0)
PCIE16B = (-78.0, -103.0)
M2 = (-72.0, 6.0)
CHIPSET = (58.0, -72.0)
HOLES = [(-115.6, 146), (40, 146), (115.6, 146), (-115.6, -8), (40, -8), (115.6, -8), (-115.6, -146), (40, -146), (115.6, -146)]
CHOKES = [(-58.5, 38.0 + i * 9.6) for i in range(8)] + [(-46.0 + i * 10.2, 111.5) for i in range(6)]
CAPS = [(-60.0 + i * 7.4, 144.5) for i in range(10)] + [(-84.0 + i * 7.6, 25.0) for i in range(4)] + \
       [(-108.0 + i * 7.0, -128.0) for i in range(5)] + [(88.0, 120.0 - i * 7.4) for i in range(3)]
FAN_HDR = [(22.0, 147.0, 0), (72.0, 147.0, 0), (118.0, -14.0, 1), (-112.0, -100.0, 1), (60.0, -148.0, 0), (-30.0, -148.0, 0)]


def tex_pcb(rng):
    n = pk.texsize(2048)
    cv = pk.Canvas(n, n, (-E, -E, E, E))
    copper = cv.new(); gold = cv.new(); silk = cv.new(); hole = cv.new()
    keep = []
    rects = []
    sx, sy = SOCK
    # inner-layer pours showing through the mask
    for (a, b, c, d, v) in ((-118, 20, 20, 150, 0.35), (20, -10, 118, 140, 0.25), (-118, -150, 30, -20, 0.22), (30, -150, 118, -20, 0.3)):
        cv.rect(copper, a, b, c, d, v, r=3)
    # CPU -> DIMM memory bus
    for i, dx in enumerate(DIMM_X):
        pts = [(sx + 26, sy + 24 - i * 12), (dx - 12 - i * 1.0, sy + 24 - i * 12), (dx - 5, sy + 24 - i * 12 - 7 + i * 0), (dx - 5, sy - 30)]
        pk.bus(cv, copper, pts, 14, 0.62, 0.3)
        pk.bus(cv, copper, [(dx - 3.2, DIMM_Y - 66), (dx - 3.2, DIMM_Y + 66)], 3, 0.62, 0.3)
    # CPU -> PCIe x16 lanes
    for i in range(16):
        xf = PCIE16[0] + 16 + i * 4.4
        pts = [(sx - 20 + i * 2.6, sy - 34), (sx - 20 + i * 2.6, 22 - i * 0.6), (xf, -6), (xf, PCIE16[1] + 5)]
        pk.bus(cv, copper, pts, 2, 0.7, 0.3)
    # chipset fan-out
    cx, cy = CHIPSET
    for k in range(10):
        a = math.radians(100 + k * 26)
        pts = [(cx + math.cos(a) * 16, cy + math.sin(a) * 16), (cx + math.cos(a) * 44, cy + math.sin(a) * 44)]
        pk.bus(cv, copper, pts, 8, 0.7, 0.3)
    # VRM power planes
    for (x, y) in CHOKES:
        cv.rect(copper, x - 4.2, y - 4.2, x + 4.2, y + 4.2, 0.9, r=0.8)
        rects.append((x - 4, y - 4, x + 4, y + 4))
    cv.rect(copper, -52, 34, sx - 30, 108, 0.7, r=2)
    cv.rect(copper, -50, 100, 10, 108, 0.7, r=2)
    keep += [(sx - 34, sy - 38, sx + 34, sy + 42), (-90, 28, -50, 118), (-68, 104, 16, 140), (X0, 28, -88, Y1)]
    keep += [(dx - 5, DIMM_Y - 74, dx + 5, DIMM_Y + 74) for dx in DIMM_X]
    keep += [(cx - 32, cy - 32, cx + 32, cy + 32), (PCIE16[0] - 3, PCIE16[1] - 5, PCIE16[0] + 95, PCIE16[1] + 5)]
    pp.trace_field(cv, copper, hole, rng, (X0 + 4, Y0 + 4, X1 - 4, Y1 - 4), n=420, pitch=0.7, width=0.32, via_r=0.5, keepouts=keep)
    # silkscreen
    def outline(a, b, c, d, t=0.45):
        cv.rect(silk, a, b, c, d, 1.0); cv.rect(silk, a + t, b + t, c - t, d - t, 0.0, mode="set")
    outline(sx - 33, sy - 37, sx + 33, sy + 37)
    for i, dx in enumerate(DIMM_X):
        outline(dx - 4.2, DIMM_Y - 72.5, dx + 4.2, DIMM_Y + 72.5)
        cv.text(silk, "DIMM_%s" % ("A1", "A2", "B1", "B2")[i], dx, DIMM_Y - 78, 2.0, rot=90)
        rects.append((dx - 4, DIMM_Y - 72, dx + 4, DIMM_Y + 72))
    outline(PCIE16[0] - 2, PCIE16[1] - 5, PCIE16[0] + 93, PCIE16[1] + 5)
    outline(PCIE16B[0] - 2, PCIE16B[1] - 5, PCIE16B[0] + 93, PCIE16B[1] + 5)
    outline(PCIE1[0] - 2, PCIE1[1] - 5, PCIE1[0] + 28, PCIE1[1] + 5)
    cv.text(silk, "PCIEX16_1", PCIE16[0] + 104, PCIE16[1], 2.2, anchor="l")
    cv.text(silk, "PCIEX1_1", PCIE1[0] + 34, PCIE1[1], 2.2, anchor="l")
    cv.text(silk, "PCIEX16_2", PCIE16B[0] + 104, PCIE16B[1], 2.2, anchor="l")
    cv.text(silk, "M2_1", M2[0] - 12, M2[1], 2.2)
    cv.text(silk, "PIKARA", 62, -128, 4.2, bold=True)  # v0.4: small maker mark (was 11.0; it sat under the subtitles)
    cv.text(silk, "Z9 PRO  ATX", 62, -135, 2.6)
    cv.text(silk, "皮卡拉科學  REV 1.0  MADE IN TAIWAN", -62, -146, 2.2)
    cv.text(silk, "CPU_FAN", 22, 141.5, 1.8); cv.text(silk, "CPU_OPT", 72, 141.5, 1.8)
    cv.text(silk, "SYS_FAN1", 108, -14, 1.8, anchor="r"); cv.text(silk, "ATX_PWR", 104, 60, 2.0, rot=90)
    cv.text(silk, "EPS_12V", -78, 136.5, 1.8); cv.text(silk, "SATA6G_1-6", 100, -70, 1.8, rot=90)
    cv.text(silk, "BAT1  CR2032", -22, -32, 1.8); cv.text(silk, "JFP1", 100, -141, 1.8); cv.text(silk, "JUSB1", 10, -141, 1.8)
    cv.text(silk, "LGA", sx, sy - 42, 2.4, bold=True)
    for i, (x, y) in enumerate(CHOKES):
        cv.text(silk, "L%d" % (i + 1), x + 6.3, y + 3.2, 1.3)
    for (x, y) in CAPS:
        cv.disc(silk, x, y, 3.6, 1.0, inner=3.2)
        rects.append((x - 3, y - 3, x + 3, y + 3))
    # audio isolation line
    cv.line(silk, [(-120, -112), (-84, -112), (-70, -126), (-70, -150)], 0.5)
    for (x, y) in HOLES:
        cv.disc(copper, x, y, 5.6, 0.0, mode="erase")
        cv.disc(gold, x, y, 4.6, 1.0, inner=2.0)
        cv.disc(hole, x, y, 2.0, 1.0)
        for k in range(8):
            a = k * math.pi / 4
            cv.disc(hole, x + 3.4 * math.cos(a), y + 3.4 * math.sin(a), 0.35, 1.0)
    rects += [(sx - 26, sy - 23, sx + 26, sy + 23), (-88, 30, -68, 118), (-66, 118, 14, 138), (cx - 31, cy - 31, cx + 31, cy + 31),
              (PCIE16[0], PCIE16[1] - 4, PCIE16[0] + 90, PCIE16[1] + 4), (X0, 30, -100, 150)]
    ao = pk.contact_ao(cv, rects, 3.0, 0.55)
    base, nrm, orm = pk.pcb_maps(cv, copper, silk, gold, hole, ao, mask_col="#090B0E", copper_col="#252E3B", rng=rng, rough_mask=0.42)
    return pk.tex_material("mb_pcb_top", base, nrm, orm, orm_has_ao=True, color=(0.02, 0.02, 0.025, 1))


def tex_pcb_bottom(rng):
    n = pk.texsize(1024)
    cv = pk.Canvas(n, n, (-E, -E, E, E))
    copper = cv.new(); gold = cv.new(); silk = cv.new(); hole = cv.new()
    for (a, b, c, d, v) in ((-118, 20, 20, 150, 0.3), (20, -10, 118, 140, 0.22), (-118, -150, 118, -20, 0.2)):
        cv.rect(copper, a, b, c, d, v, r=3)
    pp.trace_field(cv, copper, hole, rng, (X0 + 4, Y0 + 4, X1 - 4, Y1 - 4), n=260, pitch=0.8, width=0.36, via_r=0.55)
    sx, sy = SOCK
    cv.rect(gold, sx - 27, sy - 23, sx + 27, sy + 23, 0.0)
    for (x, y) in HOLES:
        cv.disc(gold, x, y, 4.6, 1.0, inner=2.0)
        cv.disc(hole, x, y, 2.0, 1.0)
    cv.text(silk, "PIKARA Z9 PRO", 0, -120, 3.0, bold=True)
    base, nrm, orm = pk.pcb_maps(cv, copper, silk, gold, hole, None, mask_col="#090B0E", copper_col="#171C24", rng=rng)
    return pk.tex_material("mb_pcb_bottom", base, nrm, orm, color=(0.02, 0.02, 0.025, 1))


def tex_sink(rng):
    """Brushed dark aluminium (tiling) + a logo plate texture for the heatsink tops."""
    n = pk.texsize(1024)
    nrm, orm = pk.brushed_maps(n, rng, "x", strength=0.6, rough=0.38, rough_var=0.14, streak=260)
    nf = pk.save_tex("mb_brushed_normal", nrm, "jpg", 92); of = pk.save_tex("mb_brushed_orm", orm, "png")
    dark = pk.material("mb_sink_dark", (0.07, 0.075, 0.085, 1), metal=0.9, rough=0.38, normal=nf, orm=of, nstrength=0.8)
    silver = pk.material("mb_sink_silver", (0.72, 0.73, 0.75, 1), metal=1.0, rough=0.36, normal=nf, orm=of, nstrength=0.8)
    yellow = pk.material("mb_accent_yellow", pk.hexc("#FFC400"), metal=0.9, rough=0.38, normal=nf, orm=of, nstrength=0.8)
    w = pk.texsize(1024)
    cv = pk.Canvas(w, w, (-32, -32, 32, 32))
    t = cv.new(); y = cv.new()
    cv.text(t, "PIKARA", 0, 3, 4.0, bold=True)
    cv.text(t, "Z9 PRO", 0, -4, 2.8)
    cv.poly(y, [(-30, -30), (-8, -30), (-30, -8)])
    cv.poly(y, [(-4, -30), (2, -30), (-30, 2), (-30, -4)])
    bn, borm = pk.brushed_maps(w, rng, "x", strength=0.5, rough=0.36, rough_var=0.12, streak=260)
    base = np.zeros((w, w, 3), np.float32) + np.array([0.07, 0.075, 0.085], np.float32)
    base = pk.comp(base, pk.hexrgb("#FFC400"), y)
    base = pk.comp(base, (0.7, 0.71, 0.73), t)
    ne = pk.normal_from_height(pk.blur(t, 1.0) * -1.2, 1.5)
    bn[:, :, :2] = np.clip(bn[:, :, :2] + ne[:, :, :2] - 0.5, 0, 1)
    borm[:, :, 2] = 0.9
    logo = pk.tex_material("mb_chipset_logo", base, bn, borm, normal_fmt="jpg", color=(0.07, 0.075, 0.085, 1), metal=0.9, rough=0.36)
    return dark, silver, yellow, logo


def tex_ssd_label(rng):
    w, h = pk.texsize(1024), pk.texsize(256)
    cv = pk.Canvas(w, h, (-40, -10, 40, 10))
    k = cv.new(); y = cv.new()
    cv.text(k, "PIKARA  NVMe SSD  2TB", -8, 4.0, 3.2, bold=True)
    cv.text(k, "PS9-2T0  PCIe 4.0 x4  M.2 2280", -6, -1.6, 2.2)
    cv.text(k, "S/N PK2611S00428   DC 3.3V 2.5A", -6.5, -6.0, 1.8)
    cv.rect(y, 27, -10, 40, 10, 1.0)
    base = np.zeros((h, w, 3), np.float32) + np.array([0.04, 0.042, 0.048], np.float32)
    base = pk.comp(base, pk.hexrgb("#FFC400"), y)
    base = pk.comp(base, (0.9, 0.9, 0.88), k)
    r = np.full((h, w), 0.45, np.float32)
    return pk.tex_material("mb_ssd_label", base, None, np.stack([np.ones_like(r), r, np.zeros_like(r)], axis=2), color=(0.05, 0.05, 0.05, 1), rough=0.45)


def tex_coin(rng):
    n = pk.texsize(512)
    cv = pk.Canvas(n, n, (-10.5, -10.5, 10.5, 10.5))
    t = cv.new()
    cv.text(t, "CR2032", 0, 2.6, 2.6, bold=True)
    cv.text(t, "3V  LITHIUM", 0, -1.6, 1.4)
    cv.text(t, "PIKARA", 0, -5.0, 1.5)
    cv.text(t, "+", 0, 6.6, 2.6, bold=True)
    cv.disc(t, 0, 0, 9.3, 1.0, inner=9.0)
    bn, borm = pk.brushed_maps(n, rng, "x", strength=0.35, rough=0.3, rough_var=0.1, streak=200)
    ne = pk.normal_from_height(pk.blur(t, 0.7) * -1.0, 1.6)
    bn[:, :, :2] = np.clip(bn[:, :, :2] + ne[:, :, :2] - 0.5, 0, 1)
    base = np.zeros((n, n, 3), np.float32) + np.array([0.78, 0.78, 0.76], np.float32)
    base = pk.comp(base, (0.45, 0.45, 0.44), t * 0.8)
    return pk.tex_material("mb_coin_cell", base, bn, borm, color=(0.78, 0.78, 0.76, 1), metal=1.0, rough=0.3)


# ----------------------------------------------------------------------------- components
def U_slot(name, length, width, height, groove_w, groove_d, along='Y'):
    """Card-edge slot body: U cross-section extruded along its length, centred, base at z=0."""
    w2, g2 = width / 2, groove_w / 2
    c = min(0.6, width * 0.1)
    prof = [(-w2, 0), (w2, 0), (w2, height - c), (w2 - c, height), (g2 + 0.5, height), (g2, height - 0.5), (g2, height - groove_d),
            (-g2, height - groove_d), (-g2, height - 0.5), (-g2 - 0.5, height), (-w2 + c, height), (-w2, height - c)]
    if along == 'Y':
        return pk.prism_xz(name, prof, -length / 2, length / 2, bevel=0.15, segs=1)
    o = pk.prism_yz(name, prof, -length / 2, length / 2, bevel=0.15, segs=1)
    return o


def build_dimm_slot(m_body, m_latch, m_gold):
    H = 7.4
    body = U_slot("_ds", DIMM_L - 6, 6.4, H, 1.5, 4.9, 'Y'); pk.assign(body, m_body)
    objs = [body]
    key = pk.box("_key", 1.5, 1.4, 4.4, loc=(0, DIMM_KEY, H - 4.9 + 2.2)); pk.apply_xform(key); pk.assign(key, m_body); objs.append(key)
    for sx in (-1, 1):
        g = pk.box("_g", 0.12, DIMM_L - 12, 3.0, loc=(sx * 0.7, 0, H - 2.6)); pk.apply_xform(g); pk.assign(g, m_gold); objs.append(g)
    for sy in (-1, 1):
        tower = pk.prism_yz("_tw", [(0, 0), (5.2, 0), (5.2, 9.5), (4.2, 15.5), (1.4, 16.5), (1.4, 12.5), (0, 11.5)], -3.4, 3.4, bevel=0.3, segs=2)
        if sy > 0:
            tower.data.transform(Matrix.Translation((0, DIMM_L / 2 - 5.2 - 0.2, 0)))
        else:
            tower.data.transform(Matrix.Translation((0, -DIMM_L / 2 + 5.2 + 0.2, 0)) @ Matrix.Scale(-1, 4, (0, 1, 0)))
            bm = bmesh.new(); bm.from_mesh(tower.data); bmesh.ops.reverse_faces(bm, faces=bm.faces[:]); bm.to_mesh(tower.data); bm.free()
        pk.assign(tower, m_latch); objs.append(tower)
    for o in objs:
        pk.uv_box(o, 1 / 30.0)
    s = pk.join("dimm_slot", objs)
    pk.shade(s, 40)
    return s


def build_pcie_slot(length, m_body, m_gold, m_steel=None, key_at=11.65):
    H, W = 11.2, 7.6
    body = U_slot("_ps", length, W, H, 1.7, 8.0, 'X'); pk.assign(body, m_body)
    body.data.transform(Matrix.Translation((length / 2, 0, 0)))
    objs = [body]
    key = pk.box("_key", 1.6, 1.6, 8.0, loc=(key_at, 0, H - 4.0)); pk.apply_xform(key); pk.assign(key, m_body); objs.append(key)
    for sy in (-1, 1):
        g = pk.box("_g", length - 4, 0.12, 5.5, loc=(length / 2, sy * 0.8, H - 4.2)); pk.apply_xform(g); pk.assign(g, m_gold); objs.append(g)
    if m_steel is not None:
        w2 = W / 2 + 0.45
        prof = [(-w2, 0.6), (-w2 + 0.45, 0.6), (-w2 + 0.45, H + 0.1), (-1.6, H + 0.1), (-1.6, H + 0.55), (-w2, H + 0.55)]
        for sy in (-1, 1):
            p = [(sy * a, b) for a, b in prof]
            arm = pk.prism_yz("_arm", p if sy < 0 else p[::-1], 1.5, length - 1.5, bevel=0.1, segs=1)
            pk.assign(arm, m_steel); objs.append(arm)
            for k in range(6):
                tab = pk.box("_tab", 3.0, 0.5, 2.2, loc=(6 + k * (length - 12) / 5, sy * (w2 - 0.2), 0.2)); pk.apply_xform(tab); pk.assign(tab, m_steel); objs.append(tab)
        latch = pk.prism_xz("_lt", [(length + 0.3, 0), (length + 7.5, 0), (length + 9.5, 6.5), (length + 7.0, 14.0), (length + 3.2, 14.0), (length + 3.2, 10.0), (length + 0.3, 10.0)], -3.2, 3.2, bevel=0.35, segs=2)
        pk.assign(latch, m_body); objs.append(latch)
    for o in objs:
        pk.uv_box(o, 1 / 30.0)
    s = pk.join("pcie_slot_%d" % int(length), objs)
    pk.shade(s, 40)
    return s


def molex(name, nx, ny, m_body, m_gold, pitch=4.2, height=12.6):
    """Mini-Fit style power header, sockets opening upwards (+Z), centred, base at z=0."""
    w, d = nx * pitch + 1.4, ny * pitch + 1.2
    holes = []
    for i in range(nx):
        for j in range(ny):
            hx, hy = -(nx - 1) * pitch / 2 + i * pitch, -(ny - 1) * pitch / 2 + j * pitch
            if (i + j) % 2 == 0:
                holes.append(pk.rrect(3.3, 3.3, 0.3, 2, hx, hy))
            else:
                holes.append(pk.chamfer_poly([(hx - 1.65, hy - 1.65), (hx + 1.65, hy - 1.65), (hx + 1.65, hy + 1.65), (hx - 1.65, hy + 1.65)], [0, 0, 1.0, 1.0]))
    body = pk.prism("_mx", pk.rrect(w, d, 0.6, 3), height - 2.0, holes=[h[::-1] for h in holes], z0=2.0, bevel=0.25, segs=2)
    pk.assign(body, m_body)
    base = pk.box("_mxb", w - 0.2, d - 0.2, 2.2, loc=(0, 0, 1.1)); pk.apply_xform(base); pk.assign(base, m_body)
    objs = [body, base]
    lat = pk.box("_mxl", min(w * 0.3, 8.0), 1.6, height * 0.62, loc=(0, d / 2 + 0.7, height * 0.6), bevel=0.3, segs=2); pk.apply_xform(lat); pk.assign(lat, m_body); objs.append(lat)
    bm = bmesh.new()
    for i in range(nx):
        for j in range(ny):
            r = bmesh.ops.create_cube(bm, size=1.0)
            bmesh.ops.scale(bm, vec=(1.0, 1.0, height - 4.5), verts=r["verts"])
            bmesh.ops.translate(bm, vec=(-(nx - 1) * pitch / 2 + i * pitch, -(ny - 1) * pitch / 2 + j * pitch, (height - 4.5) / 2 + 2.0), verts=r["verts"])
    pins = pk.obj_from_bm("_mxp", bm); pk.assign(pins, m_gold); objs.append(pins)
    for o in objs:
        pk.uv_box(o, 1 / 30.0)
    s = pk.join(name, objs)
    pk.shade(s, 40)
    return s


def pin_header(name, nx, ny, m_body, m_gold, shroud=False, pitch=2.54, wall=False):
    w, d = nx * pitch, ny * pitch
    objs = []
    base = pk.box("_hb", w, d, 2.5, loc=(0, 0, 1.25), bevel=0.2, segs=1); pk.apply_xform(base); pk.assign(base, m_body); objs.append(base)
    if shroud:
        sh = pk.prism("_hs", pk.rrect(w + 3.4, d + 3.4, 0.5, 2), 8.6, holes=[pk.rrect(w + 1.6, d + 1.6, 0.3, 2)[::-1]], z0=0.0, bevel=0.2, segs=1)
        pk.assign(sh, m_body); objs.append(sh)
    if wall:
        wl = pk.box("_hw", w, 0.9, 6.2, loc=(0, d / 2 + 0.6, 3.1), bevel=0.15, segs=1); pk.apply_xform(wl); pk.assign(wl, m_body); objs.append(wl)
    bm = bmesh.new()
    for i in range(nx):
        for j in range(ny):
            r = bmesh.ops.create_cube(bm, size=1.0)
            bmesh.ops.scale(bm, vec=(0.64, 0.64, 6.0), verts=r["verts"])
            bmesh.ops.translate(bm, vec=(-(nx - 1) * pitch / 2 + i * pitch, -(ny - 1) * pitch / 2 + j * pitch, 2.5 + 3.0), verts=r["verts"])
    pins = pk.obj_from_bm("_hp", bm); pk.assign(pins, m_gold); objs.append(pins)
    for o in objs:
        pk.uv_box(o, 1 / 30.0)
    s = pk.join(name, objs)
    pk.shade(s, 40)
    return s


def finned_sink(name, length, width, height, nfins, mats, along='Y', slant=6.0, logo=False):
    """Extruded comb-profile heatsink with slanted ends, top accent rail; centred, base at z=0."""
    dark, silver, yellow, _ = mats
    w2 = width / 2
    base_h = 4.0
    fw = width / (nfins * 2 - 1)
    prof = [(-w2, 0), (w2, 0)]
    x = w2
    for i in range(nfins):
        top = height - (1.5 if i in (0, nfins - 1) else 0.0) - 2.2 * abs((i + 0.5) / nfins - 0.5)
        prof += [(x, top - 0.4), (x - 0.4, top), (x - fw + 0.4, top), (x - fw, top - 0.4)]
        x -= fw
        if i < nfins - 1:
            prof += [(x, base_h), (x - fw, base_h)]
            x -= fw
    body = pk.prism_xz("_fs", prof, -length / 2, length / 2, bevel=0.2, segs=1)
    # slanted end cuts
    for sy in (-1, 1):
        cut = pk.box("_cut", width * 2, 30, height * 3, loc=(0, sy * (length / 2 + 15 - 0.01), height + 4.0), rot=(sy * math.radians(-90 + 62), 0, 0))
        cut.location = (0, sy * (length / 2 + 13.2 - slant * 0.5), height * 0.5 + 9)
        pk.boolean(body, cut)
    pk.clean(body, 1e-4)
    pk.assign(body, dark)
    pk.uv_box(body, 1 / 40.0)
    objs = [body]
    rail = pk.box("_rail", width * 0.34, length * 0.5, 1.0, loc=(0, 0, height - 0.2), bevel=0.3, segs=2)
    pk.apply_xform(rail); pk.assign(rail, yellow); pk.uv_box(rail, 1 / 40.0); objs.append(rail)
    s = pk.join(name, objs)
    if along == 'X':
        s.data.transform(Matrix.Rotation(math.pi / 2, 4, 'Z'))
    pk.shade(s, 38)
    return s


def port_block(name, y0, y1, h, openings, m_shell, m_dark, depth=17.0):
    """Rear IO connector stack. openings: (yc, zc, w, h, tongue_material or None, round)."""
    x_front = X0 - 2.2
    shell = pk.box("_sh", depth, y1 - y0, h, loc=(x_front + depth / 2, (y0 + y1) / 2, Z + h / 2), bevel=0.4, segs=2)
    pk.apply_xform(shell)
    objs = []
    for (yc, zc, w, hh, mt, rnd) in openings:
        if rnd:
            cut = pk.cyl("_c", w / 2, 18, loc=(x_front + 2, yc, Z + zc), segs=24, axis='X')
        else:
            cut = pk.box("_c", 18, w, hh, loc=(x_front + 2, yc, Z + zc), bevel=min(0.5, hh * 0.15), segs=2)
        pk.apply_xform(cut)
        pk.boolean(shell, cut)
        if mt is not None and not rnd:
            tg = pk.box("_tg", 8.0, w - 2.4, max(0.8, hh * 0.28), loc=(x_front + 5.0, yc, Z + zc - hh * 0.1), bevel=0.15, segs=1)
            pk.apply_xform(tg); pk.assign(tg, mt); objs.append(tg)
        elif rnd and mt is not None:
            ring = pk.lathe("_ring", [(w / 2, 0), (w / 2 + 1.5, 0), (w / 2 + 1.5, 1.6), (w / 2 + 1.0, 2.2), (w / 2, 2.2), (w / 2, 0)], segs=24)
            ring.data.transform(Matrix.Translation((x_front - 1.9, yc, Z + zc)) @ Matrix.Rotation(-math.pi / 2, 4, 'Y'))
            pk.assign(ring, mt); objs.append(ring)
    pk.clean(shell, 1e-4)
    pk.assign(shell, m_shell)
    back = pk.box("_bk", 1.0, y1 - y0 - 1.6, h - 1.6, loc=(x_front + depth - 4.0, (y0 + y1) / 2, Z + h / 2)); pk.apply_xform(back); pk.assign(back, m_dark)
    objs += [shell, back]
    for o in objs:
        pk.uv_box(o, 1 / 30.0)
    return pk.join(name, objs)


def build(lod):
    rng = np.random.default_rng(SEED)
    m_top = tex_pcb(rng)
    m_bot = tex_pcb_bottom(rng)
    sink = tex_sink(rng)
    dark, silver, yellow, logo = sink
    m_edge = pk.material("mb_pcb_edge", "#2E2A22", rough=0.6)
    m_blk = pk.material("mb_plastic_black", (0.028, 0.03, 0.034, 1), rough=0.42)
    m_gry = pk.material("mb_plastic_grey", (0.22, 0.23, 0.25, 1), rough=0.45)
    m_ylw = pk.material("mb_plastic_yellow", pk.hexc("#FFC400"), rough=0.42)
    m_gold = pk.material("mb_contact_gold", (0.95, 0.72, 0.30, 1), metal=1.0, rough=0.28)
    m_steel = pk.material("mb_steel", (0.66, 0.67, 0.69, 1), metal=1.0, rough=0.3)
    m_dark = pk.material("mb_cavity_dark", (0.012, 0.012, 0.015, 1), rough=0.6)
    m_blue = pk.material("mb_usb_blue", pk.hexc("#1E6BD6"), rough=0.4)

    # ------------------------------------------------------------------ pcb
    pcb = pk.prism("pcb", pk.rrect(BW, BH, 2.0, 4), BT, holes=[pk.circle_pts(2.0, 20, x, y)[::-1] for (x, y) in HOLES], z0=0.0, bevel=0.12, segs=1)
    pk.assign_faces(pcb, [m_top, m_bot, m_edge], lambda p: 0 if p.normal.z > 0.9 else (1 if p.normal.z < -0.9 else 2))
    pk.uv_const(pcb, 0.99, 0.99)
    pk.uv_planar(pcb, (-E, -E, E, E), faces=lambda p: p.normal.z > 0.9)
    pk.uv_planar(pcb, (-E, -E, E, E), faces=lambda p: p.normal.z < -0.9, flip_u=True)
    pk.shade(pcb, 30)
    pk.part(pcb, 15, "主機板電路板（多層 PCB）", "Multi-layer PCB", (0, 0, 0))

    # ------------------------------------------------------------------ cpu socket
    sx, sy = SOCK
    PKW, PKH = 45.6, 38.1
    objs = []
    frame = pk.prism("_frame", pk.rrect(51.0, 43.6, 1.6, 4), 3.4, holes=[pk.rrect(PKW, PKH, 0.9, 3)[::-1]], z0=Z, bevel=0.3, segs=2)
    pk.assign(frame, m_blk); objs.append(frame)
    floor = pk.prism("_floor", pk.rrect(PKW + 0.2, PKH + 0.2, 0.9, 3), SOCK_FLOOR - 0.25, holes=[pk.rrect(14.6, 12.6, 0.5, 2)[::-1]], z0=Z, bevel=0.0)
    pk.assign(floor, m_gry); objs.append(floor)
    for kx in (-14.0, 14.0):
        for ky in (-1, 1):
            nub = pk.cyl("_nub", 0.7, 2.0, loc=(kx, ky * (PKH / 2), Z + SOCK_FLOOR + 0.9), segs=12)
            pk.apply_xform(nub); pk.assign(nub, m_blk); objs.append(nub)
    for i in range(8):
        for j in range(6):
            c = pp.mlcc("_sc", 1.0, 0.5, 0.5); c.location = (-5.4 + i * 1.55, -4.2 + j * 1.7, Z); pk.apply_xform(c); objs.append(c)
    for o in objs:
        if not o.data.uv_layers:
            pk.uv_box(o, 1 / 30.0)
        o.data.transform(Matrix.Translation((sx, sy, 0)))
    sock = pk.join("cpu_socket", objs)
    pk.shade(sock, 40)
    # contact pins: slanted gold blades, row strips share mesh data
    pin = pk.box("_pin", 0.34, 0.62, 0.5, loc=(0, 0, 0.2), rot=(math.radians(28), 0, 0))
    pk.apply_xform(pin); pk.assign(pin, m_gold); pk.uv_const(pin)
    pin2 = pk.new_obj("_pin2", pin.data.copy())
    row_full = pk.strip("socket_pin_row43", pin, 43, 1.0, axis=0)
    row_seg = pk.strip("socket_pin_row14", pin2, 14, 1.0, axis=0)
    first_f = first_s = True
    zp = Z + SOCK_FLOOR - 0.3
    for j in range(-17, 18):
        if abs(j) <= 6:
            for s_ in (-1, 1):
                if first_s:
                    row_seg.parent = sock; row_seg.location = (sx + s_ * 14.5, sy + j, zp); first_s = False
                else:
                    pk.inst(row_seg, (sx + s_ * 14.5, sy + j, zp), parent=sock, name="socket_pin_row14")
        else:
            if first_f:
                row_full.parent = sock; row_full.location = (sx, sy + j, zp); first_f = False
            else:
                pk.inst(row_full, (sx, sy + j, zp), parent=sock, name="socket_pin_row43")
    # independent loading mechanism (child node, can be hidden / animated by the scene)
    objs = []
    zt = Z + 3.4 + 0.25
    plate = pk.prism("_lp", pk.rrect(57.0, 48.0, 3.0, 4), 0.9, holes=[pk.rrect(39.6, 35.0, 2.6, 4)[::-1]], z0=zt, bevel=0.2, segs=1)
    pk.assign(plate, m_steel); objs.append(plate)
    for s_ in (-1, 1):
        press = pk.box("_pr", 9.0, 2.6, 1.3, loc=(s_ * 19.9, 0, zt - 0.3), bevel=0.4, segs=2); pk.apply_xform(press); pk.assign(press, m_steel); objs.append(press)
    hinge = pk.cyl("_hinge", 1.5, 44.0, loc=(0, 25.2, zt + 0.2), segs=16, axis='X'); pk.apply_xform(hinge); pk.assign(hinge, m_steel); objs.append(hinge)
    tongue = pk.box("_tn", 12.0, 6.0, 0.9, loc=(0, -26.6, zt + 0.45), bevel=0.3, segs=2); pk.apply_xform(tongue); pk.assign(tongue, m_steel); objs.append(tongue)
    lever = pk.sweep("_lever", pk.fillet_path([(-24, -27.6, zt + 0.6), (30.6, -27.6, zt + 0.6), (30.6, 22.0, zt + 0.6), (36.5, 22.0, zt + 2.6), (36.5, 30.0, zt + 2.6)], 2.4, pk.seg(6, 3)), 0.95, segs=10)
    pk.assign(lever, m_steel); objs.append(lever)
    hook = pk.box("_hk", 3.0, 5.0, 3.4, loc=(32.5, 4.0, zt - 0.8), bevel=0.4, segs=2); pk.apply_xform(hook); pk.assign(hook, m_steel); objs.append(hook)
    for (ax, ay) in ((-26, -21.5), (26, 21.5), (-26, 21.5)):
        scr = pk.cyl("_scr", 2.6, 1.6, loc=(ax, ay, zt + 1.1), segs=6, bevel=0.3); pk.apply_xform(scr); pk.assign(scr, m_steel); objs.append(scr)
    for o in objs:
        pk.uv_box(o, 1 / 30.0)
        o.data.transform(Matrix.Translation((sx, sy, 0)))
    ilm = pk.join("ilm", objs)
    pk.shade(ilm, 40)
    ilm.parent = sock
    ilm["label_zh"] = "CPU 固定扣具 (ILM)"; ilm["label_en"] = "Independent loading mechanism"; ilm["explode"] = [0, 0, 18]
    pk.part(sock, 3, "CPU 插槽 (LGA)", "LGA CPU socket", (0, 0, 52))

    # ------------------------------------------------------------------ DIMM slots
    ds = pk.empty("dimm_slots")
    slot = build_dimm_slot(m_blk, m_ylw, m_gold)
    pp.scatter(slot, [(x, DIMM_Y, Z) for x in DIMM_X], ds, name="dimm_slot")
    pk.part(ds, 4, "記憶體插槽 (DIMM) ×4", "DIMM slots x4", (0, 0, 40))

    # ------------------------------------------------------------------ PCIe slots
    ps = pk.empty("pcie_slots")
    s16 = build_pcie_slot(89.0, m_blk, m_gold, m_steel)
    s16.name = "pcie_x16"; s16.parent = ps; s16.location = (PCIE16[0], PCIE16[1], Z)
    s16b = build_pcie_slot(89.01, m_gry, m_gold, None)
    s16b.name = "pcie_x16_2"; s16b.parent = ps; s16b.location = (PCIE16B[0], PCIE16B[1], Z)
    s1 = build_pcie_slot(25.0, m_gry, m_gold, None)
    s1.name = "pcie_x1"; s1.parent = ps; s1.location = (PCIE1[0], PCIE1[1], Z)
    pk.part(ps, 5, "PCIe 擴充插槽（強化 x16、x16、x1）", "PCIe slots (reinforced x16, x16, x1)", (0, 0, 32))

    # ------------------------------------------------------------------ VRM heatsinks
    h1 = finned_sink("_vh1", 88.0, 18.0, 30.0, 6, sink, 'Y')
    h1.data.transform(Matrix.Translation((-77.0, 73.0, Z + 1.6)))
    h2 = finned_sink("_vh2", 78.0, 18.0, 26.0, 6, sink, 'X')
    h2.data.transform(Matrix.Translation((-26.0, 128.0, Z + 1.6)))
    pads = []
    for (cx_, cy_, w_, d_) in ((-77.0, 73.0, 15, 84), (-26.0, 128.0, 74, 15)):
        p = pk.box("_tp", w_, d_, 1.7, loc=(cx_, cy_, Z + 0.85)); pk.apply_xform(p)
        pk.assign(p, pk.material("mb_thermal_pad", (0.2, 0.21, 0.24, 1), rough=0.85)); pk.uv_box(p, 1 / 30.0); pads.append(p)
    vh = pk.join("vrm_heatsinks", [h1, h2] + pads)
    pk.shade(vh, 38)
    pk.part(vh, 1, "VRM 供電散熱片", "VRM heatsinks", (0, 0, 78))

    # ------------------------------------------------------------------ chokes + capacitors
    cc = pk.empty("chokes_caps")
    ch = pp.choke("mb_choke", 7.6, 5.4, "R15")
    pp.scatter(ch, [(x, y, Z) for (x, y) in CHOKES], cc, name="mb_choke")
    cp = pp.solid_cap("mb_cap", 3.1, 8.0, accent="#FFC400")
    pp.scatter(cp, [(x, y, Z) for (x, y) in CAPS], cc, name="mb_cap")
    pk.part(cc, 8, "電感與固態電容", "Chokes and solid capacitors", (0, 0, 24))

    # ------------------------------------------------------------------ chipset heatsink
    cx, cy = CHIPSET
    objs = []
    outline = pk.chamfer_poly([(-31, -31), (31, -31), (31, 31), (-31, 31)], [9, 3, 9, 3])
    blk = pk.prism("_ch", outline, 7.0, z0=Z + 1.2, bevel=0.6, segs=3)
    pk.assign_faces(blk, [logo, dark], lambda p: 0 if p.normal.z > 0.9 else 1)
    pk.uv_box(blk, 1 / 40.0)
    pk.uv_planar(blk, (-32, -32, 32, 32), faces=lambda p: p.normal.z > 0.9)
    objs.append(blk)
    for k in range(7):
        g = pk.box("_gr", 1.3, 20.0 - k * 1.6, 0.9, loc=(12.0 + k * 2.6, 17.0 - k * 0.8, Z + 8.5), bevel=0.25, segs=1)
        pk.apply_xform(g); pk.assign(g, silver); pk.uv_box(g, 1 / 40.0); objs.append(g)
    base = pk.box("_cb", 30, 30, 1.3, loc=(0, 0, Z + 0.65)); pk.apply_xform(base); pk.assign(base, m_blk); pk.uv_box(base, 1 / 40.0); objs.append(base)
    for (ax, ay) in ((-26, 26), (26, -26)):
        scr = pk.cyl("_scr", 2.2, 1.2, loc=(ax, ay, Z + 8.5), segs=12, bevel=0.3); pk.apply_xform(scr); pk.assign(scr, m_steel); pk.uv_const(scr); objs.append(scr)
    for o in objs:
        o.data.transform(Matrix.Translation((cx, cy, 0)))
    chs = pk.join("chipset_heatsink", objs)
    pk.shade(chs, 38)
    pk.part(chs, 2, "晶片組散熱片", "Chipset heatsink", (0, 0, 46))

    # ------------------------------------------------------------------ M.2 slot + SSD
    mx, my = M2
    objs = []
    conn = pk.box("_m2c", 6.0, 22.0, 4.0, loc=(mx, my, Z + 2.0), bevel=0.3, segs=2); pk.apply_xform(conn); pk.assign(conn, m_blk); objs.append(conn)
    slotcut = pk.box("_m2s", 4.0, 19.5, 1.2, loc=(mx + 2.2, my, Z + 2.5)); pk.apply_xform(slotcut); pk.boolean(conn, slotcut)
    post = pk.cyl("_post", 2.6, 2.0, loc=(mx + 3.0 + 80.0, my, Z + 1.0), segs=6); pk.apply_xform(post); pk.assign(post, m_gold); objs.append(post)
    for o in objs:
        pk.uv_box(o, 1 / 30.0)
    m2 = pk.join("m2_slot", objs)
    pk.shade(m2, 40)
    # SSD
    sz = Z + 2.0
    objs = []
    ol = [(mx + 2.4, my - 11), (mx + 83.0, my - 11), (mx + 83.0, my - 2.6)] + \
         [(mx + 83.0 - 2.6 * math.sin(a), my + 2.6 * -math.cos(a)) for a in np.linspace(0, math.pi, 9)] + [(mx + 83.0, my + 11), (mx + 2.4, my + 11)]
    spcb = pk.prism("_sp", ol, 0.8, z0=sz, bevel=0.05, segs=1); pk.assign(spcb, pk.material("mb_ssd_pcb", "#0C1410", rough=0.45)); pk.uv_box(spcb, 1 / 30.0); objs.append(spcb)
    lab = pk.box("_lab", 72.0, 20.0, 0.12, loc=(mx + 42.0, my, sz + 0.8 + 1.25 + 0.06)); pk.apply_xform(lab)
    pk.assign(lab, tex_ssd_label(rng)); pk.uv_const(lab, 0.01, 0.01)
    pk.uv_planar(lab, (mx + 2.0, my - 10.0, mx + 82.0, my + 10.0), faces=lambda p: p.normal.z > 0.9); objs.append(lab)
    mk = pp.chip_marking("mb_ssd_nand_marking", 12, 16, ["PIKARA", "NAND 1TB"], res=256, seed=9)
    for k, (w_, h_, xo) in enumerate(((10, 10, 13), (12, 16, 32), (12, 16, 50), (8, 10, 67))):
        c = pp.ic("_sc%d" % k, w_, h_, 1.25, mk, lead="none"); c.location = (mx + xo, my, sz + 0.8); pk.apply_xform(c); objs.append(c)
    scr = pk.cyl("_ss", 2.8, 0.9, loc=(mx + 83.0, my, sz + 0.8 + 0.45), segs=16, bevel=0.25); pk.apply_xform(scr); pk.assign(scr, m_steel); pk.uv_const(scr); objs.append(scr)
    for i in range(30):
        g = pk.box("_sg", 1.6, 0.34, 0.03, loc=(mx + 3.4, my - 9.4 + i * 0.5 * 1.25, sz + 0.81)); pk.apply_xform(g); pk.assign(g, m_gold); pk.uv_const(g); objs.append(g)
    ssd = pk.join("ssd", objs)
    pk.shade(ssd, 40)
    ssd.parent = m2
    ssd["label_zh"] = "M.2 NVMe 固態硬碟"; ssd["label_en"] = "M.2 NVMe SSD"; ssd["explode"] = [0, 0, 24]
    pk.part(m2, 6, "M.2 插槽與固態硬碟", "M.2 slot with NVMe SSD", (0, 0, 58))

    # ------------------------------------------------------------------ rear IO
    blocks = []
    blocks.append(port_block("_p1", 130, 144.5, 15.6, [(137.2, 4.6, 12.4, 4.6, m_blk, False), (137.2, 11.0, 12.4, 4.6, m_blk, False)], m_steel, m_dark))
    blocks.append(port_block("_p2", 108, 126, 17.2, [(117, 4.8, 14.2, 4.8, m_blk, False), (117, 12.2, 15.6, 4.8, m_blk, False)], m_steel, m_dark))
    blocks.append(port_block("_p3", 90, 104.5, 15.6, [(97.2, 4.6, 12.4, 4.6, m_blue, False), (97.2, 11.0, 12.4, 4.6, m_blue, False)], m_steel, m_dark))
    blocks.append(port_block("_p4", 72, 86.5, 15.6, [(79.2, 4.6, 12.4, 4.6, m_blue, False), (79.2, 11.0, 12.4, 4.6, m_blue, False)], m_steel, m_dark))
    blocks.append(port_block("_p5", 50, 68, 28.6, [(59, 4.6, 12.4, 4.6, m_blue, False), (59, 11.0, 12.4, 4.6, m_blue, False), (59, 21.2, 14.6, 11.0, m_gold, False)], m_steel, m_dark))
    blocks.append(port_block("_p6", 33, 46.5, 34.0, [(39.7, 6.0, 6.2, 0, m_gold, True), (39.7, 17.0, 6.2, 0, m_ylw, True), (39.7, 28.0, 6.2, 0, m_gold, True)], m_blk, m_dark))
    # RJ45 link LEDs
    for dy, col in ((-5.4, "#FFC400"), (5.4, "#7FE0C2")):
        led = pk.box("_led", 0.6, 2.4, 1.6, loc=(X0 - 2.3, 59 + dy, Z + 27.4)); pk.apply_xform(led)
        pk.assign(led, pk.material("mb_led_" + col.lstrip("#"), pk.hexc(col), rough=0.3, emission=pk.hexc(col), emit_strength=1.5)); pk.uv_const(led); blocks.append(led)
    io = pk.join("io_shield_ports", blocks)
    pk.shade(io, 40)
    pk.part(io, 7, "後置 I/O 連接埠（USB、HDMI、RJ45、音效）", "Rear IO ports (USB, HDMI, RJ45, audio)", (-46, 0, 14))

    # ------------------------------------------------------------------ power connectors
    a24 = molex("atx24", 2, 12, m_blk, m_gold)
    a24.data.transform(Matrix.Translation((112.0, 60.0, Z)) @ Matrix.Rotation(-math.pi / 2, 4, 'Z') @ Matrix.Rotation(math.pi / 2, 4, 'Z') @ Matrix.Identity(4))
    pk.part(a24, 9, "24-pin ATX 主電源插座", "24-pin ATX power connector", (30, 0, 30))
    e8 = molex("eps8", 4, 2, m_blk, m_gold)
    e8.data.transform(Matrix.Translation((-78.0, 145.0, Z)))
    pk.part(e8, 10, "8-pin EPS CPU 電源插座", "8-pin EPS CPU power connector", (0, 26, 30))

    # ------------------------------------------------------------------ SATA
    objs = []
    for k in range(3):
        yc = -52.0 - k * 19.0
        holes = []
        for j in range(2):
            zc = 3.0 + j * 5.0
            holes.append([(yc - 6.5, zc - 1.1), (yc + 6.5, zc - 1.1), (yc + 6.5, zc + 1.1), (yc - 4.4, zc + 1.1), (yc - 4.4, zc + 2.2), (yc - 6.5, zc + 2.2)])
        b = pk.prism_yz("_sata", pk.rrect(17.0, 10.6, 0.6, 3, yc, 5.5), X1 - 13.0, X1 + 1.0, holes=[h[::-1] for h in holes], bevel=0.25, segs=2)
        b.data.transform(Matrix.Translation((0, 0, Z)))
        pk.assign(b, m_blk); pk.uv_box(b, 1 / 30.0); objs.append(b)
        for j in range(2):
            t = pk.box("_st", 8.0, 10.0, 0.7, loc=(X1 - 5.0, yc + 1.0, Z + 3.0 + j * 5.0)); pk.apply_xform(t); pk.assign(t, m_gold); pk.uv_const(t); objs.append(t)
    sata = pk.join("sata_ports", objs)
    pk.shade(sata, 40)
    pk.part(sata, 11, "SATA 6Gb/s 連接埠 ×6", "SATA 6Gb/s ports x6", (34, 0, 12))

    # ------------------------------------------------------------------ battery
    bx, by = -22.0, -45.0
    objs = []
    holder = pk.prism("_bh", pk.circle_pts(11.6, pk.seg(40, 16)), 3.4, holes=[pk.circle_pts(10.15, pk.seg(40, 16))[::-1]], z0=Z, bevel=0.25, segs=1)
    pk.assign(holder, m_blk); pk.uv_const(holder); objs.append(holder)
    hb = pk.cyl("_bhb", 10.2, 0.6, loc=(0, 0, Z + 0.3), segs=40); pk.apply_xform(hb); pk.assign(hb, m_blk); pk.uv_const(hb); objs.append(hb)
    coin = pk.cyl("_coin", 10.0, 3.2, loc=(0, 0, Z + 0.6 + 1.6), segs=48, bevel=0.35, bsegs=2); pk.apply_xform(coin)
    pk.assign(coin, tex_coin(rng)); pk.uv_planar(coin, (-10.5, -10.5, 10.5, 10.5)); objs.append(coin)
    clip = pk.box("_clip", 5.0, 3.0, 0.5, loc=(0, 9.8, Z + 4.0), bevel=0.15, segs=1); pk.apply_xform(clip); pk.assign(clip, m_steel); pk.uv_const(clip); objs.append(clip)
    for o in objs:
        o.data.transform(Matrix.Translation((bx, by, 0)))
    bat = pk.join("battery", objs)
    pk.shade(bat, 40)
    pk.part(bat, 12, "CMOS 電池 (CR2032)", "CMOS battery (CR2032)", (0, 0, 36))

    # ------------------------------------------------------------------ headers
    fh = pk.empty("fan_headers")
    h4 = pin_header("fan_header_4pin", 4, 1, m_blk, m_gold, wall=True)
    pp.scatter(h4, [(x, y, Z, math.pi / 2 if r else 0.0) for (x, y, r) in FAN_HDR], fh, name="fan_header_4pin")
    jfp = pin_header("front_panel_header", 10, 2, m_blk, m_gold); jfp.parent = fh; jfp.location = (100.0, -147.0, Z)
    usb2 = pin_header("usb2_header", 5, 2, m_blk, m_gold); usb2.parent = fh; usb2.location = (10.0, -147.0, Z)
    usb2b = pk.inst(usb2, (28.0, -147.0, Z), parent=fh, name="usb2_header")
    usb3 = pin_header("usb3_header", 10, 2, m_blue, m_gold, shroud=True, pitch=2.0); usb3.parent = fh; usb3.location = (114.0, 0.0, Z); usb3.rotation_euler = (0, 0, math.pi / 2)
    aud = pin_header("audio_header", 5, 2, m_blk, m_gold); aud.parent = fh; aud.location = (-100.0, -147.0, Z)
    pk.part(fh, 13, "風扇與前面板排針", "Fan and front-panel headers", (0, 0, 16))

    # ------------------------------------------------------------------ misc components
    mc = pk.empty("misc_components")
    sio = pp.ic("super_io", 14, 14, 1.4, pp.chip_marking("mb_sio_marking", 14, 14, ["PIKARA", "PK8628E", "2611"], res=256, seed=12), lead="qfn")
    sio.parent = mc; sio.location = (-50.0, -128.0, Z)
    aud_ic = pp.ic("audio_codec", 7, 7, 1.0, pp.chip_marking("mb_audio_marking", 7, 7, ["PKA", "1220"], res=256, seed=13), lead="qfn")
    aud_ic.parent = mc; aud_ic.location = (-98.0, -116.0, Z)
    bios = pp.ic("bios_flash", 5.3, 8, 1.8, pp.chip_marking("mb_bios_marking", 5.3, 8, ["BIOS", "25Q256"], res=256, seed=14), lead="qfn")
    bios.parent = mc; bios.location = (86.0, -30.0, Z)
    lan = pp.ic("lan_controller", 9, 9, 1.0, pp.chip_marking("mb_lan_marking", 9, 9, ["PKL", "I226"], res=256, seed=15), lead="qfn")
    lan.parent = mc; lan.location = (-98.0, 10.0, Z)
    mos = pp.mosfet("mb_mosfet", 5.0, 6.0, 1.0)
    pp.scatter(mos, [(x - 14.5, y, Z, math.pi / 2) for (x, y) in CHOKES[:8]] + [(x, y + 13.0, Z, 0.0) for (x, y) in CHOKES[8:]], mc, name="mb_mosfet")
    ml = pp.mlcc("mb_mlcc", 2.0, 1.25, 1.1)
    pos = []
    r2 = np.random.default_rng(SEED + 3)
    for (a, b, c, d, n_) in ((-10, -12, 30, 30, 26), (66, 100, 82, 140, 22), (-110, -90, -20, -70, 40), (64, -30, 112, -10, 16), (-48, 24, 10, 32, 18), (0, -140, 110, -112, 26)):
        for _ in range(n_):
            pos.append((float(r2.uniform(a, c)), float(r2.uniform(b, d)), Z, float(r2.choice([0.0, math.pi / 2]))))
    pp.scatter(ml, pos, mc, name="mb_mlcc")
    acap = pp.solid_cap("mb_audio_cap", 2.6, 6.0, accent="#D9A441")
    pp.scatter(acap, [(-90.0 + i * 6.6, -143.0 + (i % 2) * 5.0, Z) for i in range(5)], mc, name="mb_audio_cap")
    pk.part(mc, 14, "控制晶片與被動元件", "Controller ICs and passives", (0, 0, 9))
    return {"sock": SOCK}


def mounts(f, ctx):
    return {
        "cpu": pk.model_pt((SOCK[0], SOCK[1], Z + SOCK_FLOOR)),
        "dimm": [pk.model_pt((x, DIMM_Y, Z + 7.4 - 4.9)) for x in DIMM_X],
        "pcie": pk.model_pt((PCIE16[0] + 89.0 / 2, PCIE16[1], Z + 11.2 - 8.0)),
        "m2": pk.model_pt((M2[0] + 42.0, M2[1], Z + 2.0)),
    }


VIEWS = {
    "beauty": dict(az=22, el=52, margin=0.86),
    "exploded": dict(az=28, el=22, explode=1.0, deep=True),
    "material": dict(az=30, el=34, target=(-0.07, 0.03, -0.21), dist=0.62),
    "io": dict(az=-62, el=22, target=(-0.33, 0.04, -0.28), dist=0.75),
    "slots": dict(az=40, el=30, target=(0.02, 0.02, 0.1), dist=0.8),
}

if __name__ == "__main__":
    pk.run_model(
        "motherboard", build, title_zh="ATX 主機板", category="hardware", script_file=os.path.abspath(__file__), views=VIEWS,
        seed=SEED, ao={"vrm_heatsinks": 1024, "chipset_heatsink": 512, "io_shield_ports": 1024, "cpu_socket": 512},
        mounts=mounts,
        allow_overlap=[["pcb", n] for n in ("cpu_socket", "dimm_slots", "pcie_slots", "vrm_heatsinks", "chokes_caps", "chipset_heatsink", "m2_slot",
                                             "io_shield_ports", "atx24", "eps8", "sata_ports", "battery", "fan_headers", "misc_components")]
        + [["vrm_heatsinks", "misc_components"], ["vrm_heatsinks", "chokes_caps"]],
        notes={"axes": "board lies flat in the XZ plane, components face +Y; rear IO at the -X edge, towards -Z; 24-pin on the +X edge",
               "mounts": "model-space (glTF) seat points. cpu: centre of the socket contact field (CPU base y=0 sits here). "
                         "dimm: centre of each slot groove floor (ram_dimm base, yaw +90 deg about Y so its length runs along Z). "
                         "pcie: centre of the reinforced x16 slot at contact depth (align gpu_card mounts.pcie_edge, rotate +90 deg about X). "
                         "Scale other models by mountScale (ratio of real sizes).",
               "children": "cpu_socket/ilm and m2_slot/ssd are child nodes with their own explode extras (parent-local)"},
        extra_manifest={"mountScale": {"cpu": round(45.0 / 305.0, 6), "ram_dimm": round(133.35 / 305.0, 6), "gpu_card": round(245.1 / 305.0, 6)},
                        "mountRotation": {"cpu": [0, 0, 0], "ram_dimm": [0, 1.570796, 0], "gpu_card": [1.570796, 0, 0]}},
    )
