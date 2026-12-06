# -*- coding: utf-8 -*-
"""Pikara Science — anthropomorphic chip mascots (shared rig, face, limbs and animation clips).

Characters are authored directly in final units: height 1.0, feet on z=0, facing -Y (glTF +Z).
Character's left is +X. All meshes are skinned to the armature `rig`; bones are prefixed `b_`
so they never collide with mesh node names.

Clips (30 fps): idle 2 s loop, wave 1.5 s, talk 1 s loop, walk 1 s loop (in place), think 2 s, cheer 1.5 s.
Morph targets: mouth = open / smile / frown / o ; eye_L, eye_R = blink (eyelid closes over the eye).
Face features (eye_*, pupil_*, brow_*, mouth) are rigid nodes parented to joints, with identity world
orientation at rest, so a scene can nudge pupil_L / pupil_R locally (+X right, +Y up) for gaze.
"""
import math
import numpy as np
import bpy
import bmesh
from mathutils import Matrix, Vector

import pk_common as pk
import pk_anim as pa

TAU = 2 * math.pi


def smooth(a, b, x):
    t = min(1.0, max(0.0, (x - a) / (b - a)))
    return t * t * (3 - 2 * t)


def pulse(t, t0, t1, t2, t3):
    """0 -> 1 between t0..t1, hold, 1 -> 0 between t2..t3."""
    return smooth(t0, t1, t) * (1 - smooth(t2, t3, t))


def weight_all(ob, bone, w=1.0):
    g = ob.vertex_groups.get(bone) or ob.vertex_groups.new(name=bone)
    g.add(list(range(len(ob.data.vertices))), w, 'REPLACE')
    return ob


def weight_fn(ob, fn):
    """fn(co) -> {bone: weight}."""
    for v in ob.data.vertices:
        for b, w in fn(v.co).items():
            if w <= 1e-4:
                continue
            g = ob.vertex_groups.get(b) or ob.vertex_groups.new(name=b)
            g.add([v.index], w, 'REPLACE')
    return ob


def bone_parent(ob, arm, bone, origin=None):
    """Rigid attachment: the object becomes a child node of the joint, keeping an identity world orientation
    (local +X = screen right, +Y(glTF) = up when the character faces +Z)."""
    if origin is not None:
        ob.data.transform(Matrix.Translation(-Vector(origin)), shape_keys=True)
        ob.location = Vector(origin)
    pk.update()
    mw = ob.matrix_world.copy()
    ob.parent = arm
    ob.parent_type = 'BONE'
    ob.parent_bone = bone
    pk.update()
    ob.matrix_world = mw
    pk.update()
    return ob


def skin(ob, arm):
    ob.parent = arm
    m = ob.modifiers.new("Armature", 'ARMATURE')
    m.object = arm
    return ob


# ----------------------------------------------------------------------------- shared materials / textures
def tex_pupil(name, iris_hex):
    n = pk.texsize(128)
    cv = pk.Canvas(n, n, (-1, -1, 1, 1))
    iris = cv.new(); core = cv.new(); hl = cv.new()
    cv.disc(iris, 0, 0, 0.98); cv.disc(core, 0, 0, 0.58)
    cv.disc(hl, -0.32, 0.36, 0.24); cv.disc(hl, 0.3, -0.34, 0.1)
    base = np.zeros((n, n, 3), np.float32) + np.array([0.02, 0.02, 0.03], np.float32)
    base = pk.comp(base, pk.hexrgb(iris_hex), iris)
    base = pk.comp(base, (0.02, 0.02, 0.03), core)
    base = pk.comp(base, (1, 1, 1), hl)
    return pk.material(name, (0.05, 0.05, 0.05, 1), rough=0.12, base=pk.save_tex(name + "_base", base, "png"), coat=0.5, coat_rough=0.05)


def tex_mouth(name):
    a = np.zeros((16, 16, 3), np.float32)
    a[:, :8] = np.array(pk.hexrgb("#3A0F14"), np.float32)
    a[:, 8:] = np.array(pk.hexrgb("#FF8E8E"), np.float32)
    return pk.material(name, (0.2, 0.05, 0.05, 1), rough=0.45, base=pk.save_tex(name + "_base", a, "png"))


# ----------------------------------------------------------------------------- face
def build_face(spec, arm, mats):
    """Eyes, pupils, lids (blink), brows, mouth (open/smile/frown/o). Everything follows b_head."""
    yf = spec["face_y"]
    R = spec["eye_r"]
    ex, ez = spec["eye_x"], spec["eye_z"]
    out = []
    for side, sx in (("L", 1), ("R", -1)):
        eye = pk.uvsphere("eye_" + side, R, segs=28, rings=14, scale=(1.0, 0.36, 1.0))
        eye.data.transform(Matrix.Translation((sx * ex, yf, ez)))
        pk.assign(eye, mats["eye"]); pk.uv_const(eye); pk.shade(eye, 80)
        n_eye = len(eye.data.vertices)

        pr = R * 0.52
        pup = pk.uvsphere("pupil_" + side, pr, segs=20, rings=10, scale=(1.0, 0.24, 1.0))
        px, pz = sx * (ex - R * 0.10), ez - R * 0.04
        pup.data.transform(Matrix.Translation((px, yf - R * 0.28, pz)))
        pk.assign(pup, mats["pupil"])
        pk.uv_planar(pup, (px - pr, pz - pr, px + pr, pz + pr), axis='Y')
        pk.shade(pup, 80)
        bone_parent(pup, arm, "b_pupil_" + side, origin=(px, yf - R * 0.28, pz)); out.append(pup)

        # eyelid: dome sliver at rest, covers the whole eye at blink = 1
        nu, nv = pk.seg(16, 10), pk.seg(10, 6)
        k = 1.07

        def lid_pts(v_lo):
            P = []
            for i in range(nu + 1):
                s = -1 + 2 * i / nu
                row = []
                for j in range(nv + 1):
                    v = 1 - (1 - v_lo) * j / nv
                    c = math.sqrt(max(0.0, 1 - v * v))
                    x = sx * ex + R * k * s * c
                    z = ez + R * k * v
                    y = yf - (0.52 * R * k * math.sqrt(max(0.0, 1 - s * s)) * c + R * 0.035)
                    row.append((x, y, z))
                P.append(row)
            return P
        lid = pk.grid_mesh("_lid_" + side, lid_pts(0.78))
        if lid.data.polygons[0].normal.y > 0:
            pk.flip(lid)
        pk.assign(lid, mats["lid"]); pk.uv_const(lid)
        pk.shade(lid, 80)
        eye = pk.join("eye_" + side, [eye, lid])
        eye.shape_key_add(name="Basis")
        kb = eye.shape_key_add(name="blink")
        Pb = lid_pts(-1.0)
        flat = [p for row in Pb for p in row]
        for i, p in enumerate(flat):
            kb.data[n_eye + i].co = p
        bone_parent(eye, arm, "b_head", origin=(sx * ex, yf, ez)); out.append(eye)

        bw = R * 1.25
        brow = pk.box("brow_" + side, bw, R * 0.22, R * 0.2, bevel=R * 0.09, segs=3)
        brow.data.transform(Matrix.Translation((sx * ex, yf - R * 0.12, ez + R * 1.38)) @ Matrix.Rotation(sx * math.radians(-7), 4, 'Y'))
        pk.assign(brow, mats["brow"]); pk.uv_const(brow); pk.shade(brow, 60)
        bone_parent(brow, arm, "b_brow_" + side, origin=(sx * ex, yf - R * 0.12, ez + R * 1.38)); out.append(brow)

    # mouth
    mz = spec["mouth_z"]
    W = spec.get("mouth_w", 0.085)
    N, M = pk.seg(20, 12), 6

    def shape(w, k, t0, upfrac=0.25):
        pts = []
        for i in range(N + 1):
            s = -1 + 2 * i / N
            zc = k * s * s
            th = t0 * math.sqrt(max(0.0, 1 - s * s)) ** 0.8
            zu = zc + th * upfrac
            zl = zc - th * (1 - upfrac)
            for j in range(M + 1):
                r = j / M
                bulge = 0.004 * math.sin(math.pi * r) * math.sqrt(max(0.0, 1 - s * s))
                pts.append((w * s, yf - 0.0035 - bulge * 0.0, mz + zu + (zl - zu) * r))
        return pts
    basis = shape(W, 0.012, 0.007)
    P = [[basis[i * (M + 1) + j] for j in range(M + 1)] for i in range(N + 1)]
    mouth = pk.grid_mesh("mouth", P)
    if mouth.data.polygons[0].normal.y > 0:
        pk.flip(mouth)
    # UV: dark interior, pink tongue in the lower middle
    me = mouth.data
    uv = me.uv_layers.new(name="UVMap").data
    for l in me.loops:
        i, j = divmod(l.vertex_index, M + 1)
        s = -1 + 2 * i / N
        tongue = (j >= M - 2) and abs(s) < 0.55
        uv[l.index].uv = (0.75 if tongue else 0.25, 0.5)
    pk.assign(mouth, mats["mouth"])
    pk.shade(mouth, 80)
    mouth.shape_key_add(name="Basis")
    for nm, args in (("open", (W * 0.86, 0.006, 0.070, 0.18)), ("smile", (W * 1.38, 0.040, 0.020, 0.3)),
                     ("frown", (W * 1.0, -0.030, 0.008, 0.5)), ("o", (W * 0.42, 0.0, 0.058, 0.5))):
        kb = mouth.shape_key_add(name=nm)
        for i, p in enumerate(shape(*args)):
            kb.data[i].co = p
    bone_parent(mouth, arm, "b_head", origin=(0.0, yf, mz)); out.append(mouth)
    return out


# ----------------------------------------------------------------------------- limbs
def build_arm(side, spec, arm, mats):
    sx = 1 if side == "L" else -1
    sh = Vector((sx * spec["shoulder_x"], 0.0, spec["shoulder_z"]))
    el = sh + Vector((sx * 0.085, 0.0, -0.105))
    wr = el + Vector((sx * 0.035, -0.02, -0.115))
    hand_c = wr + Vector((sx * 0.012, -0.006, -0.045))
    r = spec.get("limb_r", 0.027)
    path = pk.fillet_path([sh - Vector((sx * 0.03, 0, 0)), sh, el, wr], 0.05, 6)
    tube = pk.sweep("_tube", path, r, segs=14)
    pk.assign(tube, mats["limb"]); pk.uv_const(tube)
    up, lo = "b_arm_upper_" + side, "b_arm_lower_" + side
    axis = (wr - el).normalized()

    def w(co):
        d = (co - el).dot(axis) + (co - el).dot((el - sh).normalized()) * 0.5
        t = smooth(-0.035, 0.035, d)
        return {up: 1 - t, lo: t}
    weight_fn(tube, w)
    hand = pk.uvsphere("_hand", 1.0, segs=20, rings=12, scale=(0.052, 0.046, 0.062))
    hand.data.transform(Matrix.Translation(hand_c))
    thumb = pk.uvsphere("_thumb", 1.0, segs=12, rings=8, scale=(0.02, 0.022, 0.034))
    thumb.data.transform(Matrix.Translation(hand_c + Vector((-sx * 0.036, -0.022, 0.018))) @ Matrix.Rotation(sx * math.radians(32), 4, 'Y'))
    cuff = pk.lathe("_cuff", [(r + 0.004, -0.012), (r + 0.017, -0.012), (r + 0.021, -0.004), (r + 0.021, 0.008), (r + 0.015, 0.014), (r + 0.004, 0.014), (r + 0.004, -0.012)], segs=20)
    q = Vector((0, 0, 1)).rotation_difference((el - wr).normalized()).to_matrix().to_4x4()
    cuff.data.transform(Matrix.Translation(wr + (wr - el).normalized() * 0.004) @ q)
    for o in (hand, thumb, cuff):
        pk.assign(o, mats["glove"]); pk.uv_const(o)
        weight_all(o, "b_hand_" + side)
    a = pk.join("arm_" + side, [tube, hand, thumb, cuff])
    pk.shade(a, 60)
    skin(a, arm)
    return a, (sh, el, wr, hand_c)


def build_leg(side, spec, arm, mats):
    sx = 1 if side == "L" else -1
    hip = Vector((sx * spec["hip_x"], 0.0, spec["body_z0"] + 0.02))
    ank = Vector((sx * spec["hip_x"], 0.0, 0.07))
    knee = (hip + ank) / 2 + Vector((0, -0.004, 0))
    r = spec.get("limb_r", 0.027) * 1.1
    tube = pk.sweep("_ltube", [hip + Vector((0, 0, 0.03)), hip, knee, ank, ank - Vector((0, 0, 0.03))], r, segs=14)
    pk.assign(tube, mats["limb"]); pk.uv_const(tube)
    up, lo = "b_leg_upper_" + side, "b_leg_lower_" + side

    def w(co):
        t = smooth(-0.03, 0.03, knee.z - co.z)
        return {up: 1 - t, lo: t}
    weight_fn(tube, w)
    shoe = pk.uvsphere("_shoe", 1.0, segs=24, rings=14, scale=(0.066, 0.105, 0.058))
    me = shoe.data
    for v in me.vertices:
        # flatten sole, raise toe cap, narrow heel
        if v.co.z < -0.036:
            v.co.z = -0.036
        if v.co.y > 0:
            v.co.x *= 0.86; v.co.z *= 0.9
    shoe.data.transform(Matrix.Translation((ank.x, -0.036, 0.046)))
    pk.assign(shoe, mats["shoe"]); pk.uv_const(shoe)
    sole = pk.prism("_sole", [(0.069 * math.cos(a) * (0.86 if math.sin(a) > 0 else 1.0), 0.108 * math.sin(a)) for a in np.linspace(0, TAU, pk.seg(28, 14), endpoint=False)],
                    0.014, z0=0.0, bevel=0.004, segs=2)
    sole.data.transform(Matrix.Translation((ank.x, -0.036, 0.0)))
    pk.assign(sole, mats["sole"]); pk.uv_const(sole)
    for o in (shoe, sole):
        weight_all(o, "b_foot_" + side)
    leg = pk.join("leg_" + side, [tube, shoe, sole])
    pk.shade(leg, 60)
    skin(leg, arm)
    return leg, (hip, knee, ank)


# ----------------------------------------------------------------------------- rig
def build_rig(spec, extra_bones=()):
    ad = bpy.data.armatures.new("rig")
    arm = bpy.data.objects.new("rig", ad)
    pk.col().objects.link(arm)
    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.mode_set(mode='EDIT')
    eb = ad.edit_bones
    z0 = spec["body_z0"]; zt = spec["body_z1"]; zm = (z0 + zt) / 2

    def bone(name, head, tail, parent=None):
        b = eb.new(name)
        b.head = head; b.tail = tail
        if parent:
            b.parent = eb[parent]
        b.use_connect = False
        return b
    bone("b_root", (0, 0, 0), (0, 0, 0.1))
    bone("b_spine", (0, 0, z0), (0, 0, zm), "b_root")
    bone("b_head", (0, 0, zm), (0, 0, zt), "b_spine")
    yf, ex, ez, R = spec["face_y"], spec["eye_x"], spec["eye_z"], spec["eye_r"]
    for side, sx in (("L", 1), ("R", -1)):
        bone("b_brow_" + side, (sx * ex, yf, ez + R * 1.38), (sx * ex, yf, ez + R * 1.38 + 0.04), "b_head")
        bone("b_pupil_" + side, (sx * ex, yf, ez), (sx * ex, yf, ez + 0.04), "b_head")
        sh = Vector((sx * spec["shoulder_x"], 0.0, spec["shoulder_z"]))
        el = sh + Vector((sx * 0.085, 0.0, -0.105))
        wr = el + Vector((sx * 0.035, -0.02, -0.115))
        bone("b_arm_upper_" + side, sh, el, "b_spine")
        bone("b_arm_lower_" + side, el, wr, "b_arm_upper_" + side)
        bone("b_hand_" + side, wr, wr + (wr - el).normalized() * 0.07, "b_arm_lower_" + side)
        hip = Vector((sx * spec["hip_x"], 0.0, z0 + 0.02)); ank = Vector((sx * spec["hip_x"], 0.0, 0.07)); knee = (hip + ank) / 2
        bone("b_leg_upper_" + side, hip, knee, "b_root")
        bone("b_leg_lower_" + side, knee, ank, "b_leg_upper_" + side)
        bone("b_foot_" + side, ank, ank + Vector((0, -0.09, -0.05)), "b_leg_lower_" + side)
    for (name, head, tail, parent) in extra_bones:
        bone(name, head, tail, parent)
    bpy.ops.object.mode_set(mode='OBJECT')
    return arm


def body_weights(ob, spec):
    z0, zt = spec["body_z0"], spec["body_z1"]
    zm = (z0 + zt) / 2
    span = (zt - z0) * 0.22

    def w(co):
        t = smooth(zm - span, zm + span, co.z)
        return {"b_spine": 1 - t, "b_head": t}
    return weight_fn(ob, w)


# ----------------------------------------------------------------------------- animation clips
def make_clips(arm, spec, has_fan=False):
    rig = pa.Rig(arm)
    MK = [("mouth", k) for k in ("open", "smile", "frown", "o")] + [("eye_L", "blink"), ("eye_R", "blink")]

    def arm_pose(r, side, raise_=0.0, fwd=0.0, bend=0.0, twist=0.0, hand=0.0):
        sg = 1 if side == "L" else -1
        r.rot("b_arm_upper_" + side, rx=-fwd, ry=-sg * raise_)
        r.rot("b_arm_lower_" + side, rx=-bend, ry=-sg * twist)
        r.rot("b_hand_" + side, ry=-sg * hand)

    def leg_pose(r, side, swing=0.0, knee=0.0, foot=0.0):
        r.rot("b_leg_upper_" + side, rx=-swing)
        r.rot("b_leg_lower_" + side, rx=knee)
        r.rot("b_foot_" + side, rx=foot)

    def fan(r, t):
        if has_fan:
            r.rot("b_fan", ry=0.0, rx=0.0, rz=0.0)
            B = r.B["b_fan"]
            from mathutils import Euler
            D = Euler((0, -t * TAU, 0), 'XYZ').to_matrix()
            r.arm.pose.bones["b_fan"].rotation_quaternion = (B.inverted() @ D @ B).to_quaternion()

    def blink(t, at, dur=0.2):
        return pulse(t, at, at + dur * 0.4, at + dur * 0.6, at + dur)

    # idle: breathing bob, tiny sway, one blink
    def idle(r, u, t):
        s = math.sin(TAU * u)
        r.move("b_root", z=0.010 * s)
        r.scale("b_spine", (1 + 0.012 * s, 1 + 0.012 * s, 1 - 0.018 * s))
        r.rot("b_head", ry=1.6 * math.sin(TAU * u + 0.6))
        for sd in ("L", "R"):
            arm_pose(r, sd, raise_=4 + 4 * s, fwd=3 * math.sin(TAU * u + 1.0), bend=6 + 4 * s)
            leg_pose(r, sd, knee=0.0)
        fan(r, u)
    rig.bake("idle", 2.0, idle, lambda u, t: {("eye_L", "blink"): blink(t, 1.2), ("eye_R", "blink"): blink(t, 1.2), ("mouth", "smile"): 0.25}, MK)

    # wave: right arm up, forearm waves, happy face
    def wave(r, u, t):
        a = pulse(t, 0.0, 0.3, 1.2, 1.5)
        r.move("b_root", z=0.012 * a)
        r.rot("b_spine", ry=5 * a)
        r.rot("b_head", ry=-4 * a)
        arm_pose(r, "R", raise_=92 * a, fwd=14 * a, bend=10 * a, twist=a * (24 + 30 * math.sin(TAU * 2.6 * (t - 0.3))), hand=a * 14 * math.sin(TAU * 2.6 * (t - 0.25)))
        arm_pose(r, "L", raise_=10 * a, bend=18 * a)
        r.move("b_brow_L", z=0.012 * a); r.move("b_brow_R", z=0.012 * a)
        fan(r, u)
    rig.bake("wave", 1.5, wave, lambda u, t: {("mouth", "smile"): pulse(t, 0.0, 0.25, 1.2, 1.5), ("mouth", "open"): 0.35 * pulse(t, 0.1, 0.35, 1.1, 1.4)}, MK)

    # talk: loopable speech gesture
    def talk(r, u, t):
        s = math.sin(TAU * u); s2 = math.sin(TAU * 2 * u)
        r.move("b_root", z=0.006 * s2)
        r.rot("b_head", rx=3 * s2, ry=3 * s)
        r.rot("b_spine", ry=2 * s)
        arm_pose(r, "L", raise_=22 + 8 * s, fwd=28 + 10 * s2, bend=62 + 16 * s, hand=10 * s2)
        arm_pose(r, "R", raise_=16 - 6 * s, fwd=20 - 8 * s2, bend=48 - 12 * s)
        r.move("b_brow_L", z=0.006 + 0.006 * s); r.move("b_brow_R", z=0.006 + 0.006 * s)
        fan(r, u)

    def talk_m(u, t):
        o = max(0.0, math.sin(TAU * 3 * u)) ** 0.8
        return {("mouth", "open"): 0.15 + 0.7 * o, ("mouth", "o"): 0.35 * max(0.0, math.sin(TAU * 2 * u + 1.0)), ("mouth", "smile"): 0.2}
    rig.bake("talk", 1.0, talk, talk_m, MK)

    # walk in place
    def walk(r, u, t):
        s = math.sin(TAU * u)
        r.move("b_root", z=0.016 * abs(math.cos(TAU * u)), x=0.012 * s)
        r.rot("b_spine", rz=5 * s, ry=2.5 * s)
        for sd, ph in (("L", 0.0), ("R", 0.5)):
            p = math.sin(TAU * (u + ph))
            lift = max(0.0, math.cos(TAU * (u + ph)))
            leg_pose(r, sd, swing=30 * p, knee=46 * lift, foot=-10 * p)
            arm_pose(r, sd, raise_=6, fwd=-30 * p, bend=22 + 14 * max(0.0, -p))
        fan(r, u)
    rig.bake("walk", 1.0, walk, lambda u, t: {("mouth", "smile"): 0.3}, MK)

    # think: hand to chin, look up, one brow raised
    def think(r, u, t):
        a = pulse(t, 0.0, 0.45, 1.55, 2.0)
        nod = math.sin(TAU * (t - 0.5) * 0.9) * a
        r.rot("b_spine", ry=-4 * a)
        r.rot("b_head", ry=7 * a, rx=-3 * a + 2 * nod)
        arm_pose(r, "R", raise_=18 * a, fwd=58 * a, bend=118 * a, hand=-10 * a)
        arm_pose(r, "L", raise_=6 * a, fwd=-12 * a, bend=30 * a)
        r.move("b_pupil_L", x=0.018 * a * spec["eye_r"] / 0.08, z=0.02 * a * spec["eye_r"] / 0.08)
        r.move("b_pupil_R", x=0.018 * a * spec["eye_r"] / 0.08, z=0.02 * a * spec["eye_r"] / 0.08)
        r.move("b_brow_L", z=0.02 * a); r.rot("b_brow_L", ry=-10 * a)
        r.move("b_brow_R", z=-0.004 * a); r.rot("b_brow_R", ry=-8 * a)
        fan(r, u)
    rig.bake("think", 2.0, think, lambda u, t: {("mouth", "o"): 0.35 * pulse(t, 0.2, 0.6, 1.4, 1.9), ("mouth", "frown"): 0.2 * pulse(t, 0.2, 0.6, 1.4, 1.9),
                                                 ("eye_L", "blink"): 0.25 * pulse(t, 0.3, 0.6, 1.5, 1.9), ("eye_R", "blink"): 0.25 * pulse(t, 0.3, 0.6, 1.5, 1.9)}, MK)

    # cheer: crouch, jump with both arms up, land
    def cheer(r, u, t):
        crouch = pulse(t, 0.0, 0.22, 0.26, 0.4) + 0.7 * pulse(t, 0.92, 1.02, 1.08, 1.3)
        air = pulse(t, 0.28, 0.6, 0.62, 0.98)
        up = pulse(t, 0.15, 0.45, 1.05, 1.5)
        r.move("b_root", z=-0.035 * crouch + 0.13 * air)
        r.scale("b_spine", (1 + 0.05 * crouch - 0.03 * air, 1 + 0.05 * crouch - 0.03 * air, 1 - 0.08 * crouch + 0.05 * air))
        for sd, ph in (("L", 0.0), ("R", 0.4)):
            arm_pose(r, sd, raise_=104 * up, fwd=16 * up, bend=18 * up + 14 * up * math.sin(TAU * 3 * t + ph), hand=14 * up * math.sin(TAU * 3 * t + ph))
            leg_pose(r, sd, swing=18 * crouch - 12 * air, knee=44 * crouch + 22 * air, foot=-18 * air)
            r.move("b_brow_" + sd, z=0.016 * up)
        r.rot("b_head", rx=-5 * up)
        fan(r, u * 2)
    rig.bake("cheer", 1.5, cheer, lambda u, t: {("mouth", "open"): 0.8 * pulse(t, 0.2, 0.45, 1.0, 1.4), ("mouth", "smile"): pulse(t, 0.1, 0.4, 1.1, 1.5)}, MK)
    return rig


# ----------------------------------------------------------------------------- common materials
def base_mats(prefix, accent_hex, skin_rgba, iris_hex):
    return {
        "eye": pk.material(prefix + "_eye_white", (0.92, 0.93, 0.95, 1), rough=0.18, coat=0.4, coat_rough=0.05),
        "pupil": tex_pupil(prefix + "_pupil", iris_hex),
        "lid": pk.material(prefix + "_eyelid", skin_rgba, rough=0.45),
        "brow": pk.material(prefix + "_brow", (0.03, 0.03, 0.04, 1), rough=0.5),
        "mouth": tex_mouth(prefix + "_mouth"),
        "limb": pk.material(prefix + "_limb", (0.035, 0.037, 0.045, 1), rough=0.42),
        "glove": pk.material(prefix + "_glove", (0.9, 0.9, 0.88, 1), rough=0.5),
        "shoe": pk.material(prefix + "_shoe", pk.hexc(accent_hex), rough=0.38, coat=0.3, coat_rough=0.1),
        "sole": pk.material(prefix + "_sole", (0.9, 0.9, 0.88, 1), rough=0.55),
        "gold": pk.material(prefix + "_gold", (0.95, 0.72, 0.30, 1), metal=1.0, rough=0.28),
    }


def assemble(spec, body_parts, mats, extra_bones=(), extra_skinned=(), has_fan=False):
    """body_parts: {"body": obj, "face": obj}; extra_skinned: [(obj, bone)]."""
    arm = build_rig(spec, extra_bones)
    body = body_parts["body"]
    body_weights(body, spec); skin(body, arm)
    face = body_parts["face"]
    skin(weight_all(face, "b_head"), arm)
    for ob, bone in extra_skinned:
        skin(weight_all(ob, bone), arm)
    build_face(spec, arm, mats)
    for sd in ("L", "R"):
        build_arm(sd, spec, arm, mats)
        build_leg(sd, spec, arm, mats)
    order = ["body", "face", "eye_L", "eye_R", "pupil_L", "pupil_R", "brow_L", "brow_R", "mouth", "arm_L", "arm_R", "leg_L", "leg_R"]
    labels = {"body": ("身體", "Body"), "face": ("臉部", "Face"), "eye_L": ("左眼", "Left eye"), "eye_R": ("右眼", "Right eye"),
              "pupil_L": ("左瞳孔", "Left pupil"), "pupil_R": ("右瞳孔", "Right pupil"), "lid_L": ("左眼瞼", "Left eyelid"), "lid_R": ("右眼瞼", "Right eyelid"),
              "brow_L": ("左眉", "Left brow"), "brow_R": ("右眉", "Right brow"), "mouth": ("嘴巴", "Mouth"),
              "arm_L": ("左手臂", "Left arm"), "arm_R": ("右手臂", "Right arm"), "leg_L": ("左腿", "Left leg"), "leg_R": ("右腿", "Right leg"),
              "fan": ("肚子上的風扇", "Belly fan")}
    names = order + [ob.name for ob, _ in extra_skinned]
    for i, n in enumerate(names):
        ob = bpy.data.objects[n]
        zh, en = labels.get(n, (n, n))
        ob["order"] = i + 1; ob["label_zh"] = zh; ob["label_en"] = en; ob["explode"] = [0.0, 0.0, 0.0]
    make_clips(arm, spec, has_fan)
    pk.update()
    return arm


def char_parts_manifest():
    """Characters are not top-level-part models: collect part info from tagged meshes."""
    out = []
    for o in sorted([o for o in bpy.context.scene.objects if o.type == 'MESH' and "order" in o.keys()], key=lambda o: o["order"]):
        out.append({"name": o.name, "label_zh": o["label_zh"], "label_en": o["label_en"], "explode": [0, 0, 0], "order": int(o["order"]), "micro": False})
    return out


VIEWS = {
    "beauty": dict(az=-24, el=10, target=(0, 0.52, 0), dist=4.7),
    "pose": dict(az=-20, el=8, clip="wave", t=0.55, target=(0, 0.52, 0), dist=4.7),
    "talk": dict(az=18, el=6, clip="talk", t=0.3, target=(0, 0.52, 0), dist=4.7),
    "cheer": dict(az=-10, el=4, clip="cheer", t=0.42, target=(0, 0.52, 0), dist=4.7),
    "think": dict(az=-30, el=8, clip="think", t=0.5, target=(0, 0.52, 0), dist=4.7),
    "walk": dict(az=-60, el=8, clip="walk", t=0.25, target=(0, 0.52, 0), dist=4.7),
    "blink": dict(az=0, el=4, clip="idle", t=0.64, target=(0, 0.52, 0), dist=4.7),
}
