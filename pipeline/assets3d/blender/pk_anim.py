# -*- coding: utf-8 -*-
"""Pikara Science — animation helpers (baked per-frame keys -> NLA tracks -> glTF clips)."""
import math
import bpy
from mathutils import Matrix, Vector, Euler, Quaternion

FPS = 30


def begin_clip(idb, name):
    """Start keying a clip on an ID (object or shape-key datablock). Returns the action."""
    ad = idb.animation_data or idb.animation_data_create()
    act = bpy.data.actions.new("%s@%s" % (name, idb.name))
    ad.action = act
    return act


def end_clip(idb, name, act, nframes):
    """Stash the action as an NLA track called `name` (tracks with equal names merge into one glTF clip)."""
    ad = idb.animation_data
    slot = getattr(ad, "action_slot", None)
    ad.action = None
    tr = ad.nla_tracks.new()
    tr.name = name
    st = tr.strips.new(name, 0, act)
    try:
        if slot is not None:
            st.action_slot = slot
    except Exception:
        pass
    try:
        st.action_frame_start = 0
        st.action_frame_end = nframes
        st.frame_start = 0
        st.frame_end = nframes
    except Exception:
        pass
    st.extrapolation = 'NOTHING'
    st.blend_type = 'REPLACE'
    return tr


def spin_clip(obj, name, seconds=1.0, axis=2, turns=1.0):
    """Linear full rotation about a local axis, one key per frame (loopable)."""
    n = int(round(seconds * FPS))
    obj.rotation_mode = 'XYZ'
    base = obj.rotation_euler.copy()
    act = begin_clip(obj, name)
    for f in range(n + 1):
        e = base.copy()
        e[axis] = base[axis] + 2 * math.pi * turns * f / n
        obj.rotation_euler = e
        obj.keyframe_insert("rotation_euler", frame=f)
    end_clip(obj, name, act, n)
    obj.rotation_euler = base


class Rig:
    """Tiny pose helper: rotations/offsets are specified in armature space relative to the rest pose."""

    def __init__(self, arm_obj):
        self.arm = arm_obj
        self.B = {b.name: b.matrix_local.to_3x3() for b in arm_obj.data.bones}
        for pb in arm_obj.pose.bones:
            pb.rotation_mode = 'QUATERNION'

    def reset(self):
        for pb in self.arm.pose.bones:
            pb.rotation_quaternion = (1, 0, 0, 0)
            pb.location = (0, 0, 0)
            pb.scale = (1, 1, 1)

    def rot(self, bone, rx=0.0, ry=0.0, rz=0.0):
        """Rotate a bone by Euler XYZ degrees about armature-space axes (relative to parent's posed frame)."""
        B = self.B[bone]
        D = Euler((math.radians(rx), math.radians(ry), math.radians(rz)), 'XYZ').to_matrix()
        self.arm.pose.bones[bone].rotation_quaternion = (B.inverted() @ D @ B).to_quaternion()

    def move(self, bone, x=0.0, y=0.0, z=0.0):
        B = self.B[bone]
        self.arm.pose.bones[bone].location = B.inverted() @ Vector((x, y, z))

    def scale(self, bone, s):
        self.arm.pose.bones[bone].scale = s if hasattr(s, "__len__") else (s, s, s)

    def key(self, frame):
        for pb in self.arm.pose.bones:
            pb.keyframe_insert("rotation_quaternion", frame=frame)
            pb.keyframe_insert("location", frame=frame)
            pb.keyframe_insert("scale", frame=frame)

    def bake(self, name, seconds, pose_fn, morph_fn=None, morph_keys=()):
        """pose_fn(rig, t01, t_seconds) poses the rig; morph_fn(t01, t) -> {(mesh_name, key_name): value}."""
        n = int(round(seconds * FPS))
        act = begin_clip(self.arm, name)
        for f in range(n + 1):
            self.reset()
            pose_fn(self, f / n, f / FPS)
            self.key(f)
        end_clip(self.arm, name, act, n)
        self.reset()
        if morph_fn is not None:
            # group by shape-key datablock
            by_key = {}
            for (mesh_name, kname) in morph_keys:
                ob = bpy.data.objects.get(mesh_name)
                if ob is None or ob.data.shape_keys is None:
                    continue
                by_key.setdefault(ob.data.shape_keys.name, (ob.data.shape_keys, []))[1].append((mesh_name, kname))
            for kn, (kd, lst) in by_key.items():
                act = begin_clip(kd, name)
                for f in range(n + 1):
                    vals = morph_fn(f / n, f / FPS)
                    for (mesh_name, kname) in lst:
                        kb = kd.key_blocks[kname]
                        kb.value = float(vals.get((mesh_name, kname), 0.0))
                        kb.keyframe_insert("value", frame=f)
                end_clip(kd, name, act, n)
                for (mesh_name, kname) in lst:
                    kd.key_blocks[kname].value = 0.0
