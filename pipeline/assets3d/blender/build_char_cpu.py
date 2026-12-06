# -*- coding: utf-8 -*-
"""char_cpu — CPU mascot: square chip body with a yellow heat-spreader face and a gold pin skirt.
Height 1.0, feet on y=0, facing +Z (glTF). Rig / clips / morphs: see pk_char.py.
"""
import os
import sys
import math
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pk_common as pk
import pk_parts as pp
import pk_char as pc
import bpy
from mathutils import Matrix, Vector

SEED = 61
SPEC = dict(body_z0=0.30, body_z1=1.0, face_y=-0.132, eye_r=0.085, eye_x=0.15, eye_z=0.735, mouth_z=0.535, mouth_w=0.095,
            shoulder_x=0.345, shoulder_z=0.60, hip_x=0.15, limb_r=0.027)
BW, BD = 0.70, 0.20
CZ = 0.65
STAND = Matrix.Rotation(math.pi / 2, 4, 'X')      # (x, y, z) -> (x, -z, y)


def tex_substrate(rng):
    n = pk.texsize(1024)
    cv = pk.Canvas(n, n, (-0.36, -0.36, 0.36, 0.36))
    copper = cv.new(); gold = cv.new(); silk = cv.new(); hole = cv.new()
    for k in range(4):
        a = k * math.pi / 2
        ca, sa = math.cos(a), math.sin(a)
        for g in range(5):
            o = (g - 2) * 0.085
            pts = [(0.2, o), (0.29, o + (g - 2) * 0.012), (0.335, o + (g - 2) * 0.012)]
            pts = [(x * ca - y * sa, x * sa + y * ca) for x, y in pts]
            pk.bus(cv, copper, pts, 7, 0.0075, 0.0034)
    for sx in (-1, 1):
        for sy in (-1, 1):
            for i in range(4):
                for j in range(4):
                    cv.disc(copper, sx * (0.295 + i * 0.013), sy * (0.295 + j * 0.013), 0.004)
    cv.poly(gold, [(-0.335, -0.335), (-0.3, -0.335), (-0.335, -0.3)])
    base, nrm, orm = pk.pcb_maps(cv, copper, silk, gold, hole, None, mask_col="#10161F", copper_col="#8A6A16", rng=rng, rough_mask=0.45)
    return pk.tex_material("char_cpu_substrate", base, nrm, orm, color=(0.03, 0.04, 0.06, 1))


def tex_plate(rng):
    n = pk.texsize(1024)
    bn, borm = pk.brushed_maps(n, rng, "x", strength=0.35, rough=0.36, rough_var=0.1, streak=280)
    cv = pk.Canvas(n, n, (-0.3, -0.3, 0.3, 0.3))
    t = cv.new()
    cv.text(t, "PIKARA P7", 0.14, -0.235, 0.028, bold=True)
    cv.poly(t, [(-0.25, -0.25), (-0.2, -0.25), (-0.25, -0.2)])
    base = np.zeros((n, n, 3), np.float32) + np.array(pk.hexrgb("#FFC400"), np.float32)
    grain = pk.value_noise(n, n, 120, rng, 2)
    base *= (0.94 + 0.1 * grain)[:, :, None]
    base = pk.comp(base, (0.45, 0.32, 0.02), t * 0.85)
    ne = pk.normal_from_height(pk.blur(t, 0.8) * -1.2, 1.5)
    bn[:, :, :2] = np.clip(bn[:, :, :2] + ne[:, :, :2] - 0.5, 0, 1)
    borm[:, :, 2] = 0.45
    return pk.tex_material("char_cpu_faceplate", base, bn, borm, normal_fmt="jpg", color=pk.hexc("#FFC400"), metal=0.45, rough=0.36)


def build(lod):
    rng = np.random.default_rng(SEED)
    mats = pc.base_mats("char_cpu", "#FFC400", pk.hexc("#FFC400"), "#B46A00")
    m_sub = tex_substrate(rng)
    m_plate = tex_plate(rng)
    m_edge = pk.material("char_cpu_edge", "#1B2430", rough=0.5)
    mats["lid"] = pk.material("char_cpu_eyelid", pk.hexc("#F2B600"), metal=0.3, rough=0.4)

    # body: substrate slab standing upright (rounded corners in the front view)
    sub = pk.box("_sub", BW, BW, BD, vbevel=0.07, vsegs=6, bevel=0.014, segs=3)
    sub.data.transform(Matrix.Translation((0, 0, CZ)) @ STAND)
    pk.assign_faces(sub, [m_sub, m_edge], lambda p: 0 if abs(p.normal.y) > 0.9 else 1)
    pk.uv_const(sub, 0.5, 0.02)
    pk.uv_planar(sub, (-0.36, CZ - 0.36, 0.36, CZ + 0.36), axis='Y', faces=lambda p: abs(p.normal.y) > 0.9)
    objs = [sub]
    # gold pin skirt (two rows) under the chip
    pin = pk.lathe("_pin", [(0, -0.062), (0.007, -0.058), (0.012, -0.046), (0.012, 0.0), (0.016, 0.004), (0.016, 0.012), (0, 0.012)], segs=12)
    for sy in (-0.055, 0.055):
        for i in range(13):
            x = -0.30 + i * 0.05
            if abs(abs(x) - SPEC["hip_x"]) < 0.045:
                continue
            p = pk.new_obj("_p", pin.data.copy()); p.data.transform(Matrix.Translation((x, sy, SPEC["body_z0"])))
            pk.assign(p, mats["gold"]); pk.uv_const(p); objs.append(p)
    pk.remove(pin)
    # LGA lands on the back, decoupling capacitors on the front margin
    for i in range(9):
        for j in range(9):
            if 2 < i < 6 and 2 < j < 6:
                continue
            l = pk.box("_land", 0.034, 0.006, 0.042, loc=(-0.24 + i * 0.06, BD / 2 + 0.001, CZ - 0.24 + j * 0.06), bevel=0.002, segs=1)
            pk.apply_xform(l); pk.assign(l, mats["gold"]); pk.uv_const(l); objs.append(l)
    for i in range(6):
        c = pp.mlcc("_c", 0.03, 0.015, 0.014)
        c.data.transform(Matrix.Translation((-0.105 + i * 0.042, -BD / 2, CZ + 0.315)) @ STAND)
        objs.append(c)
    body = pk.join("body", objs)
    pk.shade(body, 45)

    # face: the heat-spreader plate
    plate = pk.prism_xz("_plate", pk.rrect(0.58, 0.58, 0.085, pk.seg(8, 4), 0, CZ), SPEC["face_y"], -BD / 2 + 0.004, bevel=0.016, segs=4)
    pk.assign(plate, m_plate)
    pk.uv_const(plate, 0.5, 0.5)
    pk.uv_planar(plate, (-0.3, CZ - 0.3, 0.3, CZ + 0.3), axis='Y', faces=lambda p: p.normal.y < -0.5)
    step = pk.prism_xz("_step", pk.rrect(0.64, 0.64, 0.09, pk.seg(8, 4), 0, CZ), -BD / 2 - 0.012, -BD / 2 + 0.004, bevel=0.006, segs=2)
    pk.assign(step, m_plate); pk.uv_const(step, 0.5, 0.5)
    face = pk.join("face", [plate, step])
    pk.shade(face, 45)

    pc.assemble(SPEC, {"body": body, "face": face}, mats)
    return {"normalise": False, "realSizeMm": None, "ao_distance": 0.2}


VIEWS = pc.VIEWS

if __name__ == "__main__":
    pk.run_model(
        "char_cpu", build, title_zh="CPU 擬人角色「小芯」", category="character", script_file=os.path.abspath(__file__), views=VIEWS,
        seed=SEED, ao={"body": 1024, "face": 512}, lod_ratio=0.45, thumb_keys=["beauty", "pose"],
        notes={"axes": "height 1.0, feet on y=0, faces +Z; character's left is +X",
               "rig": "armature `rig`; bones b_root, b_spine, b_head, b_brow_L/R, b_pupil_L/R, b_arm_upper/lower_L/R, b_hand_L/R, b_leg_upper/lower_L/R, b_foot_L/R",
               "morphs": "mouth: open/smile/frown/o; eye_L, eye_R: blink. pupil_L / pupil_R are separate rigid nodes (local +X right, +Y up)"},
    )
