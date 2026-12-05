# -*- coding: utf-8 -*-
"""char_ram — memory-module mascot: tall DIMM stick body with heat-spreader shell, comb fins as hair,
gold contact fingers, blue / violet accents. Height 1.0, feet on y=0, facing +Z (glTF). See pk_char.py.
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

SEED = 63
Z0, Z1 = 0.28, 0.94
BW, BD = 0.34, 0.15
SPEC = dict(body_z0=Z0, body_z1=Z1, face_y=-0.094, eye_r=0.056, eye_x=0.078, eye_z=Z0 + 0.475, mouth_z=Z0 + 0.36, mouth_w=0.058,
            shoulder_x=0.168, shoulder_z=0.57, hip_x=0.085, limb_r=0.024)
VIOLET, ICE = "#7A6CFF", "#5CC8FF"


def tex_brushed(rng):
    n = pk.texsize(512)
    nrm, orm = pk.brushed_maps(n, rng, "y", strength=0.6, rough=0.38, rough_var=0.14, streak=180)
    nf = pk.save_tex("char_ram_brushed_normal", nrm, "jpg", 92); of = pk.save_tex("char_ram_brushed_orm", orm, "png")
    mk = lambda name, col, metal=0.9: pk.material(name, col, metal=metal, rough=0.38, normal=nf, orm=of, nstrength=0.8)
    return mk("char_ram_alu_dark", (0.07, 0.075, 0.10, 1)), mk("char_ram_violet", pk.hexc(VIOLET), 0.6), mk("char_ram_ice", pk.hexc(ICE), 0.6)


def tex_label(rng):
    w, h = pk.texsize(512), pk.texsize(256)
    cv = pk.Canvas(w, h, (-0.12, -0.06, 0.12, 0.06))
    k = cv.new()
    cv.text(k, "PIKARA", -0.03, 0.024, 0.026, bold=True)
    cv.text(k, "DDR5 32GB", -0.02, -0.012, 0.018)
    cv.text(k, "6000 CL30", -0.022, -0.04, 0.013)
    x = 0.062
    while x < 0.108:
        bw = float(rng.choice([0.002, 0.004, 0.006]))
        cv.rect(k, x, -0.045, x + bw, 0.04, 1.0); x += bw + float(rng.choice([0.003, 0.005]))
    base = np.zeros((h, w, 3), np.float32) + np.array([0.92, 0.93, 0.95], np.float32)
    base = pk.comp(base, (0.08, 0.07, 0.2), k)
    r = np.full((h, w), 0.5, np.float32)
    return pk.tex_material("char_ram_label", base, None, np.stack([np.ones_like(r), r, np.zeros_like(r)], axis=2), color=(0.9, 0.9, 0.9, 1), rough=0.5)


def build(lod):
    rng = np.random.default_rng(SEED)
    mats = pc.base_mats("char_ram", VIOLET, (0.1, 0.1, 0.3, 1), "#4A3FD0")
    dark, violet, ice = tex_brushed(rng)
    m_panel = pk.material("char_ram_facepanel", pk.hexc("#2A2E7A"), rough=0.3, coat=0.5, coat_rough=0.08)
    mats["lid"] = pk.material("char_ram_eyelid", pk.hexc("#3A3FA0"), rough=0.35)
    mats["brow"] = pk.material("char_ram_brow", pk.hexc(ICE), rough=0.45)
    m_pcb = pk.material("char_ram_pcb", (0.02, 0.025, 0.035, 1), rough=0.45)
    hw = BW / 2
    objs = []
    # PCB core with notch and gold fingers
    nx = -0.03
    outline = [(-hw + 0.012, Z0), (nx - 0.012, Z0), (nx - 0.012, Z0 + 0.03), (nx + 0.012, Z0 + 0.03), (nx + 0.012, Z0), (hw - 0.012, Z0),
               (hw - 0.012, Z0 + 0.12), (-hw + 0.012, Z0 + 0.12)]
    pcb = pk.prism_xz("_pcb", outline, -0.02, 0.02, bevel=0.003, segs=1); pk.assign(pcb, m_pcb); objs.append(pcb)
    for sy in (-1, 1):
        for i in range(15):
            x = -hw + 0.026 + i * 0.0205
            if abs(x - nx) < 0.02:
                continue
            f = pk.box("_f", 0.012, 0.004, 0.05, loc=(x, sy * 0.0205, Z0 + 0.033), bevel=0.0015, segs=1); pk.apply_xform(f); pk.assign(f, mats["gold"]); objs.append(f)
    # heat-spreader shell (front + back halves meet at the top) with comb fins
    for sy in (-1, 1):
        ya, yb = (-BD / 2, -0.004) if sy < 0 else (0.004, BD / 2)
        shell = [(-hw, Z0 + 0.10), (-hw + 0.03, Z0 + 0.07), (hw - 0.03, Z0 + 0.07), (hw, Z0 + 0.10), (hw, Z1 - 0.05), (hw - 0.035, Z1), (-hw + 0.035, Z1), (-hw, Z1 - 0.05)]
        o = pk.prism_xz("_sh", shell, ya, yb, bevel=0.012, segs=3); pk.assign(o, dark); objs.append(o)
        nt = 7
        for i in range(nt):
            xa = -hw + 0.05 + i * (BW - 0.1) / (nt - 1)
            tip = 1.0 - 0.022 * abs(i - (nt - 1) / 2) / ((nt - 1) / 2)
            tooth = [(xa - 0.014, Z1 - 0.01), (xa + 0.014, Z1 - 0.01), (xa + 0.010, tip), (xa - 0.010, tip)]
            o = pk.prism_xz("_t", tooth, ya + 0.012, yb - (0.0 if sy < 0 else 0.012) - (0.012 if sy < 0 else 0.0) + (0.012 if sy < 0 else 0.0), bevel=0.004, segs=2)
            pk.assign(o, violet if i % 2 == 0 else dark); objs.append(o)
    # accents on the front: violet wedges, ice stripe, label on the belly
    for sx in (-1, 1):
        wedge = [(sx * 0.07, Z0 + 0.105), (sx * 0.15, Z0 + 0.105), (sx * 0.15, Z0 + 0.20), (sx * 0.115, Z0 + 0.235)]
        o = pk.prism_xz("_w", wedge if sx > 0 else wedge[::-1], -BD / 2 - 0.008, -BD / 2 + 0.004, bevel=0.004, segs=2); pk.assign(o, violet); objs.append(o)
        side = pk.box("_sd", 0.006, BD * 0.5, 0.26, loc=(sx * (hw + 0.001), 0, Z0 + 0.32), bevel=0.002, segs=1); pk.apply_xform(side); pk.assign(side, ice); objs.append(side)
    for o in objs:
        pk.uv_box(o, 6.0)
    lab = pk.prism_xz("_lab", pk.rrect(0.20, 0.085, 0.008, 3, 0, Z0 + 0.175), BD / 2 + 0.0, BD / 2 + 0.003, bevel=0.0)
    pk.assign(lab, tex_label(rng)); pk.uv_const(lab, 0.02, 0.02)
    pk.uv_planar(lab, (-0.12, Z0 + 0.115, 0.12, Z0 + 0.235), axis='Y', faces=lambda p: p.normal.y > 0.9, flip_u=True)
    objs.append(lab)
    body = pk.join("body", objs)
    pk.shade(body, 45)

    face = pk.prism_xz("face", pk.rrect(0.285, 0.30, 0.045, pk.seg(6, 3), 0, Z0 + 0.435), SPEC["face_y"], -BD / 2 + 0.004, bevel=0.01, segs=3)
    pk.assign(face, m_panel); pk.uv_box(face, 6.0)
    pk.shade(face, 45)
    pc.assemble(SPEC, {"body": body, "face": face}, mats)
    return {"normalise": False, "realSizeMm": None, "ao_distance": 0.2}


VIEWS = pc.VIEWS

if __name__ == "__main__":
    pk.run_model(
        "char_ram", build, title_zh="記憶體擬人角色「小憶」", category="character", script_file=os.path.abspath(__file__), views=VIEWS,
        seed=SEED, ao={"body": 1024}, lod_ratio=0.45, thumb_keys=["beauty", "pose"],
        notes={"axes": "height 1.0, feet on y=0, faces +Z; character's left is +X",
               "rig": "armature `rig`; bones as char_cpu",
               "morphs": "mouth: open/smile/frown/o; eye_L, eye_R: blink. pupil_L / pupil_R are separate rigid nodes (local +X right, +Y up)"},
    )
