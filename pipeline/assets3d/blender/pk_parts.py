# -*- coding: utf-8 -*-
"""Pikara Science — reusable parametric electronic components (original, procedural).

IC packages, chokes, capacitors, MOSFETs and PCB trace fields shared by the hardware generators.
"""
import math
import bpy
import bmesh
import numpy as np

import pk_common as pk
from pk_common import (Canvas, material, tex_material, box, cyl, prism, lathe, join, shade, assign, assign_faces,
                       uv_const, uv_planar, apply_xform, obj_from_bm, inst, bus, value_noise, normal_from_height, comp)


def chip_marking(name, w, h, lines, res=512, dot=True, tone=0.36, body=(0.035, 0.037, 0.04), seed=3):
    """Black moulded-epoxy package top with laser-etched text -> material (base + normal + orm)."""
    if bpy.data.materials.get(name):
        return bpy.data.materials[name]
    rng = np.random.default_rng(seed)
    n = pk.texsize(res)
    E = max(w, h) / 2
    cv = Canvas(n, n, (-E, -E, E, E))
    t = cv.new()
    nl = len(lines)
    lh = min(h * 0.62 / max(nl, 1), w * 0.2)
    for i, s in enumerate(lines):
        y = (nl - 1) / 2 * lh * 1.25 - i * lh * 1.25
        cv.text(t, s, 0, y, lh * (0.8 if i else 0.95), bold=(i == 0))
    if dot:
        cv.disc(t, -w / 2 + min(w, h) * 0.13, -h / 2 + min(w, h) * 0.13, min(w, h) * 0.045)
    grain = value_noise(n, n, 3, rng, 2)
    base = np.zeros((n, n, 3), np.float32) + np.asarray(body, np.float32)
    base *= (0.85 + 0.3 * grain)[:, :, None]
    base = comp(base, (tone, tone, tone * 0.97), t * 0.9)
    hm = grain * 0.25 - t * 0.8
    nrm = normal_from_height(hm, 1.2)
    rough = np.clip(0.5 + (grain - 0.5) * 0.2 + t * 0.25, 0, 1)
    orm = np.stack([np.ones_like(rough), rough, np.zeros_like(rough)], axis=2)
    return tex_material(name, base, nrm, orm, color=(0.04, 0.04, 0.045, 1), rough=0.5)


def m_epoxy():
    return material("ic_epoxy_black", (0.03, 0.032, 0.035, 1), metal=0.0, rough=0.55)


def m_tin():
    return material("tin_lead", (0.8, 0.8, 0.78, 1), metal=1.0, rough=0.35)


def ic(name, w, h, t, mat_top, lead="bga", z0=0.0, mat_body=None, standoff=0.22):
    """IC package centred on the origin, sitting on z0. lead: 'bga' (solder-ball rim), 'qfn' (side pads), 'none'."""
    E = max(w, h) / 2
    mat_body = mat_body or m_epoxy()
    so = standoff if lead == "bga" else 0.03
    body = box("_icb", w, h, t - so, loc=(0, 0, z0 + so + (t - so) / 2), bevel=min(0.08, t * 0.15), segs=2)
    apply_xform(body)
    assign_faces(body, [mat_top, mat_body], lambda p: 0 if p.normal.z > 0.9 else 1)
    uv_const(body, 0.03, 0.03)
    uv_planar(body, (-E, -E, E, E), faces=lambda p: p.normal.z > 0.9)
    objs = [body]
    if lead == "bga":
        ball = material("solder_ball", (0.78, 0.78, 0.8, 1), metal=1.0, rough=0.3)
        pitch = 0.8 if min(w, h) < 20 else 1.0
        nx, ny = int((w - 0.8) / pitch), int((h - 0.8) / pitch)
        bm = bmesh.new()
        for i in range(nx + 1):
            for j in range(ny + 1):
                if 0 < i < nx and 0 < j < ny:
                    continue
                x = -nx * pitch / 2 + i * pitch; y = -ny * pitch / 2 + j * pitch
                r = bmesh.ops.create_cone(bm, cap_ends=False, segments=6, radius1=pitch * 0.3, radius2=pitch * 0.3, depth=so + 0.06)
                bmesh.ops.translate(bm, vec=(x, y, z0 + so / 2), verts=r["verts"])
        b = obj_from_bm("_icballs", bm)
        assign(b, ball); uv_const(b)
        objs.append(b)
    elif lead == "qfn":
        bm = bmesh.new()
        n = max(3, int(min(w, h) / 0.65))
        for side in range(4):
            L = w if side % 2 == 0 else h
            for k in range(n):
                u = -(n - 1) * 0.5 * (L * 0.8 / n) + k * (L * 0.8 / n)
                r = bmesh.ops.create_cube(bm, size=1.0)
                if side % 2 == 0:
                    sc = (L * 0.38 / n, 0.3, 0.2); pos = (u, (h / 2) * (1 if side == 0 else -1), z0 + 0.1)
                else:
                    sc = (0.3, L * 0.38 / n, 0.2); pos = ((w / 2) * (1 if side == 1 else -1), u, z0 + 0.1)
                bmesh.ops.scale(bm, vec=sc, verts=r["verts"])
                bmesh.ops.translate(bm, vec=pos, verts=r["verts"])
        b = obj_from_bm("_icpads", bm)
        assign(b, m_tin()); uv_const(b)
        objs.append(b)
    ob = join(name, objs)
    shade(ob, 40)
    return ob


def choke(name, s=6.5, h=4.0, label="R22", z0=0.0):
    """Moulded power inductor with etched value marking and side terminals."""
    mt = chip_marking("choke_top_" + label, s, s, [label], res=256, dot=False, tone=0.5, body=(0.10, 0.10, 0.105), seed=5)
    mb = material("choke_ferrite", (0.085, 0.085, 0.09, 1), metal=0.3, rough=0.6)
    body = box("_ch", s, s, h, loc=(0, 0, z0 + h / 2 + 0.05), bevel=s * 0.07, segs=3, vbevel=s * 0.12)
    apply_xform(body)
    assign_faces(body, [mt, mb], lambda p: 0 if p.normal.z > 0.9 else 1)
    uv_const(body, 0.03, 0.03)
    uv_planar(body, (-s / 2, -s / 2, s / 2, s / 2), faces=lambda p: p.normal.z > 0.9)
    objs = [body]
    for sx in (-1, 1):
        t = box("_cht", 0.5, s * 0.55, h * 0.45, loc=(sx * (s / 2 + 0.05), 0, z0 + h * 0.225), bevel=0.08, segs=1)
        apply_xform(t); assign(t, m_tin()); uv_const(t); objs.append(t)
    ob = join(name, objs)
    shade(ob, 40)
    return ob


def solid_cap(name, r=2.5, h=6.0, z0=0.0, accent="#141618"):
    """Polymer aluminium capacitor: can with crimp groove, rounded top and polarity marking."""
    alu = material("cap_can_alu", (0.82, 0.83, 0.85, 1), metal=1.0, rough=0.28)
    slv = material("cap_mark_" + accent.lstrip("#"), accent, metal=0.0, rough=0.4)
    prof = [(r * 0.96, z0), (r, z0 + 0.25), (r, z0 + h * 0.2), (r * 0.93, z0 + h * 0.24), (r, z0 + h * 0.28), (r, z0 + h - r * 0.22),
            (r * 0.97, z0 + h - r * 0.08), (r * 0.88, z0 + h), (0, z0 + h)]
    can = lathe("_can", prof, segs=24)
    assign(can, alu); uv_const(can)
    mk = prism("_mk", [(r * 0.8 * math.cos(a), r * 0.8 * math.sin(a)) for a in np.linspace(-math.pi / 2, math.pi / 2, 9)], 0.03, z0=z0 + h - 0.01)
    assign(mk, slv); uv_const(mk)
    base = cyl("_cb", r * 1.03, 0.3, loc=(0, 0, z0 + 0.15), segs=24)
    apply_xform(base); assign(base, material("cap_base_black", (0.02, 0.02, 0.022, 1), rough=0.5)); uv_const(base)
    ob = join(name, [can, mk, base])
    shade(ob, 50)
    return ob


def mlcc(name, l=1.6, w=0.8, h=0.8, z0=0.0, color="#B58B5E"):
    body = box("_mb", l * 0.62, w * 0.94, h * 0.94, loc=(0, 0, z0 + h / 2), bevel=h * 0.08, segs=1)
    apply_xform(body); assign(body, material("mlcc_ceramic_" + color.lstrip("#"), color, rough=0.55)); uv_const(body)
    objs = [body]
    for sx in (-1, 1):
        e = box("_me", l * 0.24, w, h, loc=(sx * l * 0.38, 0, z0 + h / 2), bevel=h * 0.1, segs=1)
        apply_xform(e); assign(e, m_tin()); uv_const(e); objs.append(e)
    ob = join(name, objs)
    shade(ob, 40)
    return ob


def mosfet(name, w=5.0, h=6.0, t=1.0, z0=0.0):
    """Power-stage style flat package with exposed metal slug and gull pads."""
    body = box("_mf", w, h, t, loc=(0, 0, z0 + t / 2 + 0.03), bevel=0.08, segs=2)
    apply_xform(body); assign(body, m_epoxy()); uv_const(body)
    slug = box("_ms", w * 0.55, h * 0.42, 0.06, loc=(0, h * 0.14, z0 + t + 0.035), bevel=0.02, segs=1)
    apply_xform(slug); assign(slug, m_tin()); uv_const(slug)
    objs = [body, slug]
    n = 5
    for k in range(n):
        for sy in (-1, 1):
            p = box("_mp", w * 0.11, 0.5, 0.25, loc=(-(n - 1) * w * 0.09 + k * w * 0.18, sy * (h / 2), z0 + 0.125))
            apply_xform(p); assign(p, m_tin()); uv_const(p); objs.append(p)
    ob = join(name, objs)
    shade(ob, 40)
    return ob


def scatter(src, positions, parent, name=None, rot_z=0.0):
    """Place linked instances of src at positions [(x, y, z) or (x, y, z, rot_z)]; src becomes the first."""
    out = []
    for i, p in enumerate(positions):
        rz = p[3] if len(p) > 3 else rot_z
        if i == 0:
            src.parent = parent; src.location = p[:3]; src.rotation_euler = (0, 0, rz)
            if name:
                src.name = name
            out.append(src)
        else:
            out.append(inst(src, p[:3], rot=(0, 0, rz), parent=parent, name=name or src.name))
    return out


def trace_field(cv, copper, hole, rng, region, n=40, pitch=0.3, width=0.14, via_r=0.28, keepouts=()):
    """Fill a rectangular region with plausible routed buses (45-degree bends) and vias."""
    x0, y0, x1, y1 = region

    def blocked(x, y):
        for (a, b, c, d) in keepouts:
            if a <= x <= c and b <= y <= d:
                return True
        return False
    for _ in range(n):
        horiz = rng.random() < 0.5
        k = int(rng.integers(2, 8))
        if horiz:
            y = rng.uniform(y0 + 1, y1 - 1); xa = rng.uniform(x0, max(x0 + 0.1, x1 - 6)); L = rng.uniform(6, max(7, (x1 - x0) * 0.6))
            j = rng.uniform(-4, 4); xm = xa + L * rng.uniform(0.3, 0.7)
            pts = [(xa, y), (xm, y), (xm + abs(j), y + j), (xa + L + abs(j), y + j)]
        else:
            x = rng.uniform(x0 + 1, x1 - 1); ya = rng.uniform(y0, max(y0 + 0.1, y1 - 6)); L = rng.uniform(6, max(7, (y1 - y0) * 0.6))
            j = rng.uniform(-4, 4); ym = ya + L * rng.uniform(0.3, 0.7)
            pts = [(x, ya), (x, ym), (x + j, ym + abs(j)), (x + j, ya + L + abs(j))]
        if any(blocked(px, py) for px, py in pts):
            continue
        if any(not (x0 <= px <= x1 and y0 <= py <= y1) for px, py in pts):
            continue
        bus(cv, copper, pts, k, pitch, width)
        for e in (0, -1):
            for q in range(k):
                d = (q - (k - 1) / 2) * pitch
                ex, ey = pts[e]
                vx, vy = (ex, ey + d) if horiz else (ex + d, ey)
                cv.disc(copper, vx, vy, via_r)
                cv.disc(hole, vx, vy, via_r * 0.45)


def gold_fingers(cv, gold, x0, x1, y0, y1, pitch, width, skip=()):
    """Edge-connector contact fingers between x0..x1 (skip = list of (xa, xb) gaps)."""
    n = int((x1 - x0) / pitch)
    for i in range(n + 1):
        x = x0 + i * pitch
        if any(a <= x <= b for a, b in skip):
            continue
        cv.rect(gold, x - width / 2, y0, x + width / 2, y1, 1.0, r=width * 0.3)
