# -*- coding: utf-8 -*-
"""char_gpu — graphics-card mascot: shroud-shaped body, glossy face panel, spinning belly fan, teal accents.
Height 1.0, feet on y=0, facing +Z (glTF). Rig / clips / morphs: see pk_char.py (extra bone b_fan).
"""
import os
import sys
import math
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pk_common as pk
import pk_char as pc
import bpy
from mathutils import Matrix, Vector

SEED = 62
Z0, Z1 = 0.30, 0.975
BW, BD = 0.74, 0.22
CZ = (Z0 + Z1) / 2
FAN_Z, FAN_R = Z0 + 0.185, 0.128
SPEC = dict(body_z0=Z0, body_z1=Z1, face_y=-0.134, eye_r=0.072, eye_x=0.15, eye_z=Z0 + 0.515, mouth_z=Z0 + 0.398, mouth_w=0.075,
            shoulder_x=0.365, shoulder_z=0.60, hip_x=0.16, limb_r=0.027)
STAND = Matrix.Rotation(math.pi / 2, 4, 'X')
TEAL = "#19C8A6"


def tex_plastic(rng):
    n = pk.texsize(512)
    g = pk.value_noise(n, n, 2, rng, 2) * 0.7 + pk.value_noise(n, n, 5, rng, 2) * 0.3
    g = (g + np.roll(g, n // 2, 0) + np.roll(g, n // 2, 1)) / 3
    nrm = pk.normal_from_height(g * 2.0, 1.2)
    r = np.clip(0.5 + (g - g.mean()) * 0.5, 0.2, 0.9)
    orm = np.stack([np.ones_like(r), r, np.zeros_like(r)], axis=2)
    nf = pk.save_tex("char_gpu_plastic_normal", nrm, "png"); of = pk.save_tex("char_gpu_plastic_orm", orm, "png")
    return (pk.material("char_gpu_shroud", (0.05, 0.055, 0.065, 1), rough=0.5, normal=nf, orm=of, nstrength=0.6),
            pk.material("char_gpu_teal", pk.hexc(TEAL), rough=0.42, normal=nf, orm=of, nstrength=0.5))


def build_fan(m_blade, m_hub):
    nb = 9
    r0, r1 = 0.03, FAN_R - 0.012
    nu, nv = pk.seg(8, 5), pk.seg(6, 4)
    P = []
    for i in range(nu + 1):
        u = i / nu
        r = r0 + (r1 - r0) * u
        sweep = math.radians(44) * (u ** 1.2)
        chord = 0.036 + 0.036 * u
        pitch = math.radians(40 - 16 * u)
        row = []
        for j in range(nv + 1):
            v = j / nv
            s = (v - 0.5) * chord
            ang = -sweep + s * math.cos(pitch) / r
            row.append((r * math.cos(ang), r * math.sin(ang), s * math.sin(pitch) * 0.7 + 0.004 * (1 - (2 * v - 1) ** 2)))
        P.append(row)
    blade = pk.grid_mesh("_blade", P)
    pk.solidify(blade, 0.004, offset=0.0)
    pk.assign(blade, m_blade); pk.uv_const(blade)
    objs = [blade]
    for k in range(1, nb):
        b = pk.new_obj("_b%d" % k, blade.data.copy()); b.data.transform(Matrix.Rotation(2 * math.pi * k / nb, 4, 'Z')); objs.append(b)
    hub = pk.lathe("_hub", [(0, 0.016), (0.024, 0.016), (0.032, 0.012), (0.035, 0.004), (0.035, -0.014), (0, -0.014)], segs=32)
    pk.assign(hub, m_hub); pk.uv_const(hub); objs.append(hub)
    cap = pk.cyl("_cap", 0.022, 0.003, loc=(0, 0, 0.0172), segs=24); pk.apply_xform(cap)
    pk.assign(cap, pk.material("char_gpu_fan_cap", pk.hexc(TEAL), metal=0.5, rough=0.3)); pk.uv_const(cap); objs.append(cap)
    fan = pk.join("fan", objs)
    pk.shade(fan, 55)
    fan.data.transform(Matrix.Translation((0, -BD / 2 - 0.016, FAN_Z)) @ STAND)
    return fan


def build(lod):
    rng = np.random.default_rng(SEED)
    mats = pc.base_mats("char_gpu", TEAL, (0.03, 0.035, 0.045, 1), "#0E9C82")
    shroud, teal = tex_plastic(rng)
    gloss = pk.material("char_gpu_facepanel", (0.035, 0.045, 0.055, 1), rough=0.2, coat=0.6, coat_rough=0.06)
    mats["lid"] = pk.material("char_gpu_eyelid", (0.06, 0.075, 0.09, 1), rough=0.35)
    mats["brow"] = pk.material("char_gpu_brow", pk.hexc(TEAL), rough=0.45)
    steel = pk.material("char_gpu_steel", (0.66, 0.67, 0.69, 1), metal=1.0, rough=0.32)
    dark = pk.material("char_gpu_cavity", (0.012, 0.012, 0.016, 1), rough=0.6)
    H = Z1 - Z0
    objs = []
    core = pk.box("_core", BW, H, BD, vbevel=0.06, vsegs=6, bevel=0.016, segs=3)
    core.data.transform(Matrix.Translation((0, 0, CZ)) @ STAND)
    pk.assign(core, shroud); objs.append(core)
    # fan well: rim ring + dark recess
    rim = pk.lathe("_rim", [(FAN_R + 0.03, 0.0), (FAN_R + 0.026, 0.016), (FAN_R + 0.008, 0.022), (FAN_R + 0.002, 0.018), (FAN_R, 0.004), (FAN_R, -0.01), (FAN_R + 0.03, -0.01), (FAN_R + 0.03, 0.0)], segs=64)
    rim.data.transform(Matrix.Translation((0, -BD / 2, FAN_Z)) @ STAND)
    pk.assign(rim, teal); objs.append(rim)
    well = pk.cyl("_well", FAN_R, 0.004, segs=48); well.data.transform(Matrix.Translation((0, -BD / 2 - 0.0005, FAN_Z)) @ STAND)
    pk.assign(well, dark); objs.append(well)
    # angular teal wedges + side trims
    for sx in (-1, 1):
        wedge = [(sx * 0.19, Z0 + 0.03), (sx * 0.34, Z0 + 0.03), (sx * 0.34, Z0 + 0.16), (sx * 0.27, Z0 + 0.23)]
        o = pk.prism_xz("_w", wedge if sx > 0 else wedge[::-1], -BD / 2 - 0.012, -BD / 2 + 0.004, bevel=0.005, segs=2); pk.assign(o, teal); objs.append(o)
        slot_m = shroud
        for k in range(3):
            xa = sx * (0.245 + k * 0.03)
            sl = [(xa - 0.008, Z0 + 0.05), (xa + 0.008, Z0 + 0.05), (xa + 0.008, Z0 + 0.12 - k * 0.012), (xa - 0.008, Z0 + 0.12 - k * 0.012)]
            o = pk.prism_xz("_s", sl, -BD / 2 - 0.016, -BD / 2 - 0.008, bevel=0.002, segs=1); pk.assign(o, slot_m); objs.append(o)
    stripe = pk.prism_xz("_stripe", [(-0.30, Z0 + 0.336), (0.30, Z0 + 0.336), (0.285, Z0 + 0.352), (-0.285, Z0 + 0.352)], -BD / 2 - 0.008, -BD / 2 + 0.004, bevel=0.003, segs=1)
    pk.assign(stripe, teal); objs.append(stripe)
    # PCIe gold fingers under the body, IO bracket on the right-hand side, power socket on top, backplate
    for i in range(16):
        x = -0.28 + i * 0.02 + (0.03 if i > 3 else 0.0)
        f = pk.box("_f", 0.012, 0.03, 0.036, loc=(x, 0, Z0 - 0.012), bevel=0.003, segs=1); pk.apply_xform(f); pk.assign(f, mats["gold"]); objs.append(f)
    tab = pk.box("_tab", 0.38, 0.022, 0.03, loc=(-0.115, 0, Z0 - 0.008), bevel=0.004, segs=1); pk.apply_xform(tab)
    pk.assign(tab, pk.material("char_gpu_pcb", (0.02, 0.03, 0.03, 1), rough=0.45)); objs.append(tab)
    br = pk.box("_br", 0.012, BD + 0.03, H - 0.04, loc=(-BW / 2 - 0.004, 0, CZ), bevel=0.003, segs=1); pk.apply_xform(br); pk.assign(br, steel); objs.append(br)
    for k in range(3):
        pt = pk.box("_pt", 0.004, 0.11, 0.04, loc=(-BW / 2 - 0.0105, 0, Z0 + 0.14 + k * 0.1), bevel=0.001, segs=1); pk.apply_xform(pt); pk.assign(pt, dark); objs.append(pt)
    pw = pk.box("_pw", 0.12, 0.07, 0.03, loc=(0.2, 0.01, Z1 + 0.01), bevel=0.005, segs=2); pk.apply_xform(pw)
    pk.assign(pw, pk.material("char_gpu_conn", (0.025, 0.025, 0.03, 1), rough=0.4)); objs.append(pw)
    for i in range(4):
        for j in range(2):
            g = pk.box("_g", 0.014, 0.014, 0.006, loc=(0.2 - 0.039 + i * 0.026, 0.01 - 0.014 + j * 0.028, Z1 + 0.0255)); pk.apply_xform(g); pk.assign(g, mats["gold"]); objs.append(g)
    bp = pk.prism_xz("_bp", pk.rrect(BW - 0.08, H - 0.08, 0.04, 4, 0, CZ), BD / 2 - 0.004, BD / 2 + 0.01, bevel=0.004, segs=2); pk.assign(bp, steel); objs.append(bp)
    for o in objs:
        pk.uv_box(o, 8.0)
    body = pk.join("body", objs)
    pk.shade(body, 45)

    face = pk.prism_xz("face", pk.chamfer_poly([(-0.31, Z0 + 0.365), (0.31, Z0 + 0.365), (0.31, Z0 + 0.645), (-0.31, Z0 + 0.645)], [0.02, 0.02, 0.06, 0.06]),
                       SPEC["face_y"], -BD / 2 + 0.004, bevel=0.012, segs=3)
    pk.assign(face, gloss); pk.uv_box(face, 4.0)
    pk.shade(face, 45)

    fan = build_fan(pk.material("char_gpu_fan_blade", (0.75, 0.8, 0.82, 1), rough=0.3, alpha=1.0), pk.material("char_gpu_fan_hub", (0.04, 0.045, 0.05, 1), rough=0.35))
    fc = (0, -BD / 2 - 0.016, FAN_Z)
    pc.assemble(SPEC, {"body": body, "face": face}, mats,
                extra_bones=[("b_fan", fc, (0, fc[1] - 0.05, FAN_Z), "b_spine")], extra_skinned=[(fan, "b_fan")], has_fan=True)
    return {"normalise": False, "realSizeMm": None, "ao_distance": 0.2}


VIEWS = pc.VIEWS

if __name__ == "__main__":
    pk.run_model(
        "char_gpu", build, title_zh="顯示卡擬人角色「小顯」", category="character", script_file=os.path.abspath(__file__), views=VIEWS,
        seed=SEED, ao={"body": 1024}, lod_ratio=0.45, thumb_keys=["beauty", "pose"],
        notes={"axes": "height 1.0, feet on y=0, faces +Z; character's left is +X",
               "rig": "armature `rig`; bones as char_cpu plus b_fan (belly fan, spins during every clip)",
               "morphs": "mouth: open/smile/frown/o; eye_L, eye_R: blink. pupil_L / pupil_R are separate rigid nodes (local +X right, +Y up)"},
    )
