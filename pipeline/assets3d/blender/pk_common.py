# -*- coding: utf-8 -*-
"""Pikara Science — shared helpers for the procedural 3D asset generators.

Runs inside Blender's bundled Python (bpy + numpy). Everything here is original,
procedural and deterministic: no external assets are read except the repo's own
OFL font (public/fonts) used to rasterise etched / silkscreen text.

Conventions
-----------
* Author models in Blender space (Z up, -Y is "front") in millimetres.
* `run_model()` normalises (largest dimension = 1.0, centred X/Y, base at z=0),
  bakes AO, exports `<id>.glb` + `<id>.lod1.glb`, renders thumbnails from the
  re-imported GLB and merges an entry into public/assets/models/manifest.json.
* glTF is Y up: (x, y, z)_blender -> (x, z, -y)_gltf. `explode` extras are stored
  already converted to glTF axes and model units.
"""
import bpy
import bmesh
import numpy as np
import math
import os
import sys
import json
import hashlib
import zlib
import struct
import time
from mathutils import Vector, Matrix, Euler, Quaternion
from mathutils.geometry import tessellate_polygon

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, "..", ".."))
MODELS_DIR = os.path.join(ROOT, "public", "assets", "models")
THUMBS_DIR = os.path.join(MODELS_DIR, "thumbs")
HDRI_DIR = os.path.join(ROOT, "public", "assets", "hdri")
WORK_DIR = os.path.join(ROOT, "out", "models_work")
MANIFEST = os.path.join(MODELS_DIR, "manifest.json")
FONT_PATH = os.path.join(ROOT, "public", "fonts", "NotoSansTC-VF.ttf")
BUILD_DATE = "2026-11-30"

LOD = 0          # 0 = full detail, 1 = reduced
MODEL_ID = "model"
_TEX = {}        # texture registry for the manifest: material name -> {maps, size}
_T0 = time.time()


def log(*a):
    print("[pk %6.1fs]" % (time.time() - _T0), *a)
    sys.stdout.flush()


# ----------------------------------------------------------------------------
# colour helpers
# ----------------------------------------------------------------------------
def srgb2lin(c):
    c = np.asarray(c, dtype=np.float64)
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def hexrgb(h):
    """'#RRGGBB' -> sRGB float triple (0..1)."""
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4))


def hexc(h, a=1.0):
    """'#RRGGBB' -> linear RGBA for Principled inputs."""
    r, g, b = srgb2lin(hexrgb(h))
    return (float(r), float(g), float(b), a)


PAL = {
    "ink": "#090D18", "bg": "#0B0F1A", "yellow": "#FFC400", "amber": "#FFB547",
    "ice": "#5CC8FF", "mint": "#7FE0C2", "gold": "#D9A441", "copper": "#C7834F",
    "pcb": "#10231E", "paper": "#EEF1F7", "violet": "#7A6CFF", "teal": "#19C8A6",
}


# ----------------------------------------------------------------------------
# scene
# ----------------------------------------------------------------------------
def reset_scene():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc = bpy.context.scene
    sc.unit_settings.system = 'NONE'
    sc.render.fps = 30
    sc.frame_start = 0
    sc.frame_end = 60
    _TEX.clear()
    return sc


def col():
    return bpy.context.scene.collection


def seg(n, lo=None):
    """Segment count reduced for LOD1."""
    if LOD == 0:
        return int(n)
    m = max(3, int(round(n * 0.5)))
    if lo is not None:
        m = max(lo, m)
    return m


def bseg(n):
    """Bevel segment count reduced for LOD1."""
    return int(n) if LOD == 0 else max(1, int(n) // 2)


def texsize(n):
    return int(n) if LOD == 0 else int(max(128, min(1024, n // 2)))


def new_obj(name, mesh=None):
    ob = bpy.data.objects.new(name, mesh)
    col().objects.link(ob)
    return ob


def obj_from_bm(name, bm, loc=(0, 0, 0), rot=None):
    me = bpy.data.meshes.new(name)
    bm.normal_update()
    bm.to_mesh(me)
    bm.free()
    ob = new_obj(name, me)
    ob.location = loc
    if rot is not None:
        ob.rotation_euler = rot
    return ob


def empty(name, loc=(0, 0, 0)):
    ob = new_obj(name, None)
    ob.empty_display_size = 0.01
    ob.location = loc
    return ob


def inst(src, loc, rot=None, scale=None, name=None, parent=None):
    """Linked duplicate (shares mesh data -> shared glTF mesh)."""
    ob = bpy.data.objects.new(name or src.name, src.data)
    col().objects.link(ob)
    ob.location = loc
    if rot is not None:
        ob.rotation_euler = rot
    if scale is not None:
        ob.scale = scale if hasattr(scale, "__len__") else (scale,) * 3
    if parent is not None:
        ob.parent = parent
    return ob


def set_parent(ob, parent):
    ob.parent = parent
    return ob


def remove(ob):
    me = ob.data
    bpy.data.objects.remove(ob, do_unlink=True)
    if me is not None and getattr(me, "users", 1) == 0:
        try:
            bpy.data.meshes.remove(me)
        except Exception:
            pass


def update():
    bpy.context.view_layer.update()


# ----------------------------------------------------------------------------
# 2D profile helpers
# ----------------------------------------------------------------------------
def circle_pts(r, n, cx=0.0, cy=0.0, a0=0.0):
    return [(cx + r * math.cos(a0 + 2 * math.pi * i / n), cy + r * math.sin(a0 + 2 * math.pi * i / n)) for i in range(n)]


def rrect(w, h, r, n=6, cx=0.0, cy=0.0):
    """Rounded rectangle outline (CCW)."""
    r = min(r, w / 2 - 1e-6, h / 2 - 1e-6)
    if r <= 0:
        return [(cx - w / 2, cy - h / 2), (cx + w / 2, cy - h / 2), (cx + w / 2, cy + h / 2), (cx - w / 2, cy + h / 2)]
    pts = []
    for (sx, sy, a0) in ((1, -1, -90), (1, 1, 0), (-1, 1, 90), (-1, -1, 180)):
        ox, oy = cx + sx * (w / 2 - r), cy + sy * (h / 2 - r)
        for i in range(n + 1):
            a = math.radians(a0 + 90.0 * i / n)
            pts.append((ox + r * math.cos(a), oy + r * math.sin(a)))
    return pts


def chamfer_poly(pts, c):
    """Chamfer every corner of a polygon by distance c (or per-corner list)."""
    out = []
    n = len(pts)
    for i in range(n):
        ci = c[i] if hasattr(c, "__len__") else c
        p = Vector(pts[i]); a = Vector(pts[i - 1]); b = Vector(pts[(i + 1) % n])
        if ci <= 0:
            out.append(tuple(p)); continue
        da = (a - p); db = (b - p)
        ca = min(ci, da.length * 0.45); cb = min(ci, db.length * 0.45)
        out.append(tuple(p + da.normalized() * ca))
        out.append(tuple(p + db.normalized() * cb))
    return out


def offset_poly(pts, d):
    """Inset (d > 0) a CCW closed polygon by distance d with miter joins."""
    P = [Vector(p) for p in pts]
    n = len(P)
    area = sum(P[i].x * P[(i + 1) % n].y - P[(i + 1) % n].x * P[i].y for i in range(n))
    sgn = 1.0 if area > 0 else -1.0
    out = []
    for i in range(n):
        t1 = (P[i] - P[i - 1]).normalized(); t2 = (P[(i + 1) % n] - P[i]).normalized()
        n1 = Vector((-t1.y, t1.x)) * sgn; n2 = Vector((-t2.y, t2.x)) * sgn
        b = n1 + n2
        if b.length < 1e-9:
            out.append(tuple(P[i] + n1 * d)); continue
        b.normalize()
        out.append(tuple(P[i] + b * (d / max(0.3, b.dot(n1)))))
    return out


def fillet_path(pts, r, n=6):
    """Round the corners of a 3D polyline with arcs of radius r."""
    pts = [Vector(p) for p in pts]
    out = [pts[0]]
    for i in range(1, len(pts) - 1):
        p = pts[i]
        a = (pts[i - 1] - p); b = (pts[i + 1] - p)
        la, lb = a.length, b.length
        a.normalize(); b.normalize()
        ang = a.angle(b)
        if ang > math.pi - 1e-3 or r <= 0:
            out.append(p); continue
        d = min(r / math.tan(ang / 2), la * 0.49, lb * 0.49)
        rr = d * math.tan(ang / 2)
        p0 = p + a * d; p1 = p + b * d
        bis = (a + b).normalized()
        c = p + bis * (rr / math.sin(ang / 2))
        v0 = p0 - c; v1 = p1 - c
        axis = v0.cross(v1)
        if axis.length < 1e-9:
            out.append(p); continue
        axis.normalize()
        tot = v0.angle(v1)
        for k in range(n + 1):
            q = Quaternion(axis, tot * k / n)
            out.append(c + q @ v0)
    out.append(pts[-1])
    return out


# ----------------------------------------------------------------------------
# mesh primitives with real detail
# ----------------------------------------------------------------------------
def _bevel_bm(bm, edges, width, segs, profile=0.5):
    if width <= 0 or not edges:
        return
    bmesh.ops.bevel(bm, geom=edges, offset=width, offset_type='OFFSET', segments=max(1, segs),
                    profile=profile, affect='EDGES', clamp_overlap=True)


def box(name, sx, sy, sz, loc=(0, 0, 0), bevel=0.0, segs=2, base=False, rot=None, vbevel=0.0, vsegs=4):
    """Box. `vbevel` rounds the vertical (Z) edges first, `bevel` then softens all edges."""
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    bmesh.ops.scale(bm, vec=(sx, sy, sz), verts=bm.verts)
    if vbevel > 0:
        ed = [e for e in bm.edges if abs(e.verts[0].co.x - e.verts[1].co.x) < 1e-9 and abs(e.verts[0].co.y - e.verts[1].co.y) < 1e-9]
        _bevel_bm(bm, ed, min(vbevel, 0.49 * min(sx, sy)), bseg(vsegs))
    if bevel > 0:
        if vbevel > 0:
            ed = [e for e in bm.edges if abs(e.verts[0].co.z - e.verts[1].co.z) < 1e-9
                  and any(abs(f.normal.z) > 0.9 for f in e.link_faces) and any(abs(f.normal.z) < 0.1 for f in e.link_faces)]
        else:
            ed = bm.edges[:]
        _bevel_bm(bm, ed, min(bevel, 0.45 * min(sx, sy, sz)), bseg(segs))
    if base:
        bmesh.ops.translate(bm, vec=(0, 0, sz / 2), verts=bm.verts)
    return obj_from_bm(name, bm, loc, rot)


def cyl(name, r, h, loc=(0, 0, 0), segs=32, bevel=0.0, bsegs=2, r2=None, base=False, rot=None, axis='Z'):
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, cap_tris=False, segments=seg(segs, 8), radius1=r, radius2=r if r2 is None else r2, depth=h)
    if bevel > 0:
        ed = [e for e in bm.edges if abs(e.verts[0].co.z - e.verts[1].co.z) < 1e-9]
        _bevel_bm(bm, ed, min(bevel, 0.45 * min(r, h)), bseg(bsegs))
    if base:
        bmesh.ops.translate(bm, vec=(0, 0, h / 2), verts=bm.verts)
    if axis == 'X':
        bmesh.ops.rotate(bm, cent=(0, 0, 0), matrix=Matrix.Rotation(math.pi / 2, 3, 'Y'), verts=bm.verts)
    elif axis == 'Y':
        bmesh.ops.rotate(bm, cent=(0, 0, 0), matrix=Matrix.Rotation(-math.pi / 2, 3, 'X'), verts=bm.verts)
    return obj_from_bm(name, bm, loc, rot)


def prism(name, outer, h, holes=(), z0=0.0, bevel=0.0, segs=2, loc=(0, 0, 0), rot=None, bevel_bottom=True, taper=1.0):
    """Extrude a 2D polygon (with optional holes) along Z. taper scales the top outline about its centroid."""
    polys = [list(outer)] + [list(hh) for hh in holes]
    flat = []
    for p in polys:
        flat += p
    bm = bmesh.new()
    cx = sum(p[0] for p in outer) / len(outer); cy = sum(p[1] for p in outer) / len(outer)
    vb = [bm.verts.new((x, y, z0)) for x, y in flat]
    vt = [bm.verts.new((cx + (x - cx) * taper, cy + (y - cy) * taper, z0 + h)) for x, y in flat]
    if len(polys) == 1:
        try:
            bm.faces.new(vb[::-1]); bm.faces.new(vt)
        except ValueError:
            pass
    else:
        tris = tessellate_polygon([[Vector((x, y, 0)) for x, y in p] for p in polys])
        for t in tris:
            try:
                bm.faces.new([vb[i] for i in t]); bm.faces.new([vt[i] for i in t])
            except ValueError:
                pass
    off = 0
    for p in polys:
        n = len(p)
        for i in range(n):
            a, b = off + i, off + (i + 1) % n
            try:
                bm.faces.new([vb[a], vb[b], vt[b], vt[a]])
            except ValueError:
                pass
        off += n
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    if bevel > 0:
        zt = z0 + h
        ed = []
        for e in bm.edges:
            z1, z2 = e.verts[0].co.z, e.verts[1].co.z
            if abs(z1 - z2) > 1e-9:
                continue
            if not bevel_bottom and abs(z1 - zt) > 1e-6:
                continue
            if len(e.link_faces) == 2 and (abs(e.link_faces[0].normal.z) > 0.9) != (abs(e.link_faces[1].normal.z) > 0.9):
                ed.append(e)
        _bevel_bm(bm, ed, min(bevel, 0.45 * abs(h)), bseg(segs))
    return obj_from_bm(name, bm, loc, rot)


def prism_xz(name, outline, y_near, y_far, **kw):
    """Prism whose outline lies in the XZ plane (front view), spanning y_near..y_far (y_near < y_far).
    The prism 'top' cap faces -Y (front)."""
    h = y_far - y_near
    ob = prism(name, outline, h, **kw)
    ob.data.transform(Matrix.Translation((0, y_far, 0)) @ Matrix.Rotation(math.pi / 2, 4, 'X'))
    ob.data.update()
    return ob


def prism_yz(name, outline, x_near, x_far, **kw):
    """Prism whose outline (y, z) lies in the YZ plane, spanning x_near..x_far."""
    h = x_far - x_near
    ob = prism(name, outline, h, **kw)
    # (x, y, z) -> (z + x_near, x, y)
    m = Matrix(((0, 0, 1, x_near), (1, 0, 0, 0), (0, 1, 0, 0), (0, 0, 0, 1)))
    ob.data.transform(m)
    ob.data.update()
    return ob


def lathe(name, profile, segs=48, loc=(0, 0, 0), rot=None):
    """Revolve a (r, z) profile around Z. Open profile ends on the axis (r=0) are merged."""
    n = seg(segs, 8)
    bm = bmesh.new()
    rings = []
    for (r, z) in profile:
        if r <= 1e-9:
            rings.append([bm.verts.new((0, 0, z))])
        else:
            rings.append([bm.verts.new((r * math.cos(2 * math.pi * i / n), r * math.sin(2 * math.pi * i / n), z)) for i in range(n)])
    for a, b in zip(rings[:-1], rings[1:]):
        for i in range(n):
            j = (i + 1) % n
            try:
                if len(a) == 1 and len(b) == 1:
                    continue
                if len(a) == 1:
                    bm.faces.new([a[0], b[j], b[i]])
                elif len(b) == 1:
                    bm.faces.new([a[i], a[j], b[0]])
                else:
                    bm.faces.new([a[i], a[j], b[j], b[i]])
            except ValueError:
                pass
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    return obj_from_bm(name, bm, loc, rot)


def sweep(name, pts, r, segs=12, cap=True, loc=(0, 0, 0), scale_y=1.0):
    """Sweep a circle (optionally flattened) along a 3D polyline with parallel transport."""
    pts = [Vector(p) for p in pts]
    n = seg(segs, 6)
    bm = bmesh.new()
    t0 = (pts[1] - pts[0]).normalized()
    up = Vector((0, 0, 1)) if abs(t0.z) < 0.9 else Vector((1, 0, 0))
    nrm = t0.cross(up).normalized()
    rings = []
    prev_t = t0
    for i, p in enumerate(pts):
        if i == 0:
            t = t0
        elif i == len(pts) - 1:
            t = (pts[i] - pts[i - 1]).normalized()
        else:
            t = ((pts[i + 1] - pts[i]).normalized() + (pts[i] - pts[i - 1]).normalized())
            if t.length < 1e-9:
                t = prev_t
            t.normalize()
        ax = prev_t.cross(t)
        if ax.length > 1e-9:
            q = Quaternion(ax.normalized(), prev_t.angle(t))
            nrm = (q @ nrm).normalized()
        nrm = (nrm - t * nrm.dot(t)).normalized()
        bi = t.cross(nrm).normalized()
        rings.append([bm.verts.new(p + (nrm * math.cos(2 * math.pi * k / n) + bi * math.sin(2 * math.pi * k / n) * scale_y) * r) for k in range(n)])
        prev_t = t
    for a, b in zip(rings[:-1], rings[1:]):
        for k in range(n):
            j = (k + 1) % n
            bm.faces.new([a[k], a[j], b[j], b[k]])
    if cap:
        bm.faces.new(rings[0][::-1]); bm.faces.new(rings[-1])
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    return obj_from_bm(name, bm, loc)


def grid_mesh(name, P, close_u=False, close_v=False, loc=(0, 0, 0)):
    """Mesh from a 2D grid of points P[i][j]."""
    bm = bmesh.new()
    V = [[bm.verts.new(p) for p in row] for row in P]
    nu, nv = len(V), len(V[0])
    for i in range(nu - (0 if close_u else 1)):
        for j in range(nv - (0 if close_v else 1)):
            i2, j2 = (i + 1) % nu, (j + 1) % nv
            try:
                bm.faces.new([V[i][j], V[i2][j], V[i2][j2], V[i][j2]])
            except ValueError:
                pass
    return obj_from_bm(name, bm, loc)


def loft(name, sections, cap=True, loc=(0, 0, 0), rot=None):
    """Skin a list of closed rings (same point count each)."""
    bm = bmesh.new()
    R = [[bm.verts.new(p) for p in s] for s in sections]
    n = len(R[0])
    for a, b in zip(R[:-1], R[1:]):
        for i in range(n):
            j = (i + 1) % n
            try:
                bm.faces.new([a[i], a[j], b[j], b[i]])
            except ValueError:
                pass
    c0, c1 = (cap if isinstance(cap, (tuple, list)) else (cap, cap))
    try:
        if c0:
            bm.faces.new(R[0][::-1])
        if c1:
            bm.faces.new(R[-1])
    except ValueError:
        pass
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    return obj_from_bm(name, bm, loc, rot)


def rsec_y(w, h, r, y, n=6, cx=0.0, cz=0.0):
    """Rounded-rectangle ring in the XZ plane at depth y (for loft along Y)."""
    return [(x, y, z) for x, z in rrect(w, h, r, n, cx, cz)]


def flip(ob):
    bm = bmesh.new(); bm.from_mesh(ob.data)
    bmesh.ops.reverse_faces(bm, faces=bm.faces[:])
    bm.to_mesh(ob.data); bm.free()
    return ob


def rsec(w, h, r, z, n=6, cx=0.0, cy=0.0):
    """Rounded-rectangle ring at height z (for loft)."""
    return [(x, y, z) for x, y in rrect(w, h, r, n, cx, cy)]


def strip(name, src, n, pitch, axis=0, centre=True):
    """n copies of src's mesh along an axis merged into one mesh object (src is consumed)."""
    apply_xform(src)
    bm = bmesh.new()
    tmp = bmesh.new(); tmp.from_mesh(src.data)
    me = bpy.data.meshes.new(name)
    off0 = -(n - 1) * pitch / 2 if centre else 0.0
    base = src.data
    parts = []
    for i in range(n):
        m2 = base.copy()
        v = [0.0, 0.0, 0.0]; v[axis] = off0 + i * pitch
        m2.transform(Matrix.Translation(v))
        bm.from_mesh(m2)
        bpy.data.meshes.remove(m2)
    tmp.free()
    bm.to_mesh(me); bm.free()
    for m in base.materials:
        me.materials.append(m)
    ob = new_obj(name, me)
    remove(src)
    return ob


def assign_faces(ob, mats, fn):
    """Assign materials per polygon: fn(poly) -> index into mats."""
    me = ob.data
    me.materials.clear()
    for m in mats:
        me.materials.append(m)
    for p in me.polygons:
        p.material_index = fn(p)
    return ob


def uvsphere(name, r, loc=(0, 0, 0), segs=24, rings=12, scale=(1, 1, 1)):
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=seg(segs, 8), v_segments=seg(rings, 6), radius=r)
    bmesh.ops.scale(bm, vec=scale, verts=bm.verts)
    return obj_from_bm(name, bm, loc)


def transform_mesh(ob, m):
    ob.data.transform(m)
    ob.data.update()
    return ob


def apply_xform(ob):
    """Bake the object transform into its (single-user) mesh."""
    ob.data.transform(ob.matrix_basis)
    ob.matrix_basis = Matrix.Identity(4)
    return ob


# ----------------------------------------------------------------------------
# modifiers
# ----------------------------------------------------------------------------
def apply_mods(ob):
    update()
    dg = bpy.context.evaluated_depsgraph_get()
    ev = ob.evaluated_get(dg)
    me = bpy.data.meshes.new_from_object(ev, preserve_all_data_layers=True, depsgraph=dg)
    old = ob.data
    ob.modifiers.clear()
    me.name = old.name
    ob.data = me
    if old.users == 0:
        bpy.data.meshes.remove(old)
    return ob


def solidify(ob, t, offset=0.0, apply=True):
    m = ob.modifiers.new("sol", 'SOLIDIFY')
    m.thickness = t; m.offset = offset; m.use_even_offset = True; m.use_quality_normals = True
    return apply_mods(ob) if apply else ob


def bevel_mod(ob, w, segs=2, angle=30.0, apply=True):
    m = ob.modifiers.new("bev", 'BEVEL')
    m.width = w; m.segments = bseg(segs); m.limit_method = 'ANGLE'; m.angle_limit = math.radians(angle)
    m.harden_normals = False; m.miter_outer = 'MITER_ARC'
    return apply_mods(ob) if apply else ob


def subsurf(ob, levels=1, apply=True):
    m = ob.modifiers.new("sub", 'SUBSURF')
    m.levels = levels; m.render_levels = levels
    return apply_mods(ob) if apply else ob


def boolean(ob, cutter, op='DIFFERENCE', keep_cutter=False):
    m = ob.modifiers.new("bool", 'BOOLEAN')
    m.operation = op; m.object = cutter
    try:
        m.solver = 'EXACT'
    except Exception:
        pass
    apply_mods(ob)
    if not keep_cutter:
        remove(cutter)
    return ob


def decimate(ob, ratio):
    arms = [m.object for m in ob.modifiers if m.type == 'ARMATURE']
    for m in list(ob.modifiers):
        if m.type == 'ARMATURE':
            ob.modifiers.remove(m)
    m = ob.modifiers.new("dec", 'DECIMATE')
    m.ratio = ratio
    m.use_collapse_triangulate = True
    apply_mods(ob)
    for a in arms:
        am = ob.modifiers.new("Armature", 'ARMATURE')
        am.object = a
    return ob


def join(name, objs):
    """Join mesh objects (materials/UV layers merged by name)."""
    objs = [o for o in objs if o is not None]
    update()
    if len(objs) > 1:
        for o in objs:
            if o.data.users > 1:
                o.data = o.data.copy()
        with bpy.context.temp_override(active_object=objs[0], object=objs[0], selected_objects=objs, selected_editable_objects=objs):
            bpy.ops.object.join()
    ob = objs[0]
    ob.name = name
    ob.data.name = name
    return ob


def shade(ob_or_mesh, angle=35.0, weighted=False):
    """Smooth shading with sharp edges above `angle`; optional weighted normals."""
    me = ob_or_mesh.data if hasattr(ob_or_mesh, "data") else ob_or_mesh
    bm = bmesh.new(); bm.from_mesh(me)
    thr = math.radians(angle)
    for e in bm.edges:
        if len(e.link_faces) == 2:
            e.smooth = e.calc_face_angle(3.14) < thr
        else:
            e.smooth = False
    for f in bm.faces:
        f.smooth = True
    bm.to_mesh(me); bm.free()
    if weighted and hasattr(ob_or_mesh, "modifiers") and me.shape_keys is None:
        m = ob_or_mesh.modifiers.new("wn", 'WEIGHTED_NORMAL')
        m.keep_sharp = True; m.weight = 60
        apply_mods(ob_or_mesh)
    return ob_or_mesh


def clean(ob, dist=1e-5):
    bm = bmesh.new(); bm.from_mesh(ob.data)
    bmesh.ops.remove_doubles(bm, verts=bm.verts[:], dist=dist)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    bm.to_mesh(ob.data); bm.free()
    return ob


def tri_count(me):
    return sum(len(p.vertices) - 2 for p in me.polygons)


# ----------------------------------------------------------------------------
# UV helpers
# ----------------------------------------------------------------------------
def _uv_layer(me, name="UVMap"):
    uv = me.uv_layers.get(name)
    if uv is None:
        uv = me.uv_layers.new(name=name)
    return uv


def uv_box(ob, scale=1.0, name="UVMap", offset=(0.0, 0.0)):
    """Box projection in object space; UV = coord * scale (tiling textures)."""
    me = ob.data
    uv = _uv_layer(me, name).data
    V = me.vertices
    for p in me.polygons:
        n = p.normal
        ax = max(range(3), key=lambda i: abs(n[i]))
        for li in p.loop_indices:
            c = V[me.loops[li].vertex_index].co
            if ax == 0:
                u, v = c.y * (1 if n.x > 0 else -1), c.z
            elif ax == 1:
                u, v = c.x * (-1 if n.y > 0 else 1), c.z
            else:
                u, v = c.x, c.y * (1 if n.z > 0 else -1)
            uv[li].uv = (u * scale + offset[0], v * scale + offset[1])
    return ob


def uv_planar(ob, bounds, axis='Z', name="UVMap", flip_u=False, faces=None):
    """Planar projection: (xmin, ymin, xmax, ymax) in the projection plane -> 0..1.
    faces: optional predicate(poly) restricting which polygons are mapped."""
    me = ob.data
    uv = _uv_layer(me, name).data
    x0, y0, x1, y1 = bounds
    V = me.vertices
    if faces is not None:
        loops = [me.loops[li] for p in me.polygons if faces(p) for li in p.loop_indices]
    else:
        loops = me.loops
    for l in loops:
        c = V[l.vertex_index].co
        if axis == 'Z':
            a, b = c.x, c.y
        elif axis == 'Y':
            a, b = c.x, c.z
        else:
            a, b = c.y, c.z
        u = (a - x0) / (x1 - x0)
        if flip_u:
            u = 1.0 - u
        uv[l.index].uv = (u, (b - y0) / (y1 - y0))
    return ob


def uv_const(ob, u=0.5, v=0.5, name="UVMap"):
    me = ob.data
    uv = _uv_layer(me, name).data
    for l in me.loops:
        uv[l.index].uv = (u, v)
    return ob


def uv_smart(ob, name="UVAO", margin=0.004, angle=66.0):
    me = ob.data
    uv = _uv_layer(me, name)
    me.uv_layers.active = uv
    update()
    for o in bpy.context.view_layer.objects:
        o.select_set(False)
    ob.select_set(True)
    bpy.context.view_layer.objects.active = ob
    bpy.ops.object.mode_set(mode='EDIT')
    bpy.ops.mesh.select_all(action='SELECT')
    bpy.ops.uv.smart_project(angle_limit=math.radians(angle), island_margin=margin, area_weight=0.0, correct_aspect=True, scale_to_bounds=False)
    bpy.ops.object.mode_set(mode='OBJECT')
    ob.select_set(False)
    return ob


# ----------------------------------------------------------------------------
# image IO
# ----------------------------------------------------------------------------
def tex_dir():
    d = os.path.join(WORK_DIR, MODEL_ID, "tex" if LOD == 0 else "tex_lod1")
    os.makedirs(d, exist_ok=True)
    return d


def write_png(path, arr):
    """arr: uint8 HxW or HxWxC (C in 1,3,4), row 0 = top."""
    arr = np.ascontiguousarray(arr)
    if arr.ndim == 2:
        arr = arr[:, :, None]
    h, w, c = arr.shape
    ct = {1: 0, 3: 2, 4: 6}[c]
    sub = arr.astype(np.int16)
    sub[:, 1:, :] -= arr[:, :-1, :].astype(np.int16)
    sub = (sub & 0xFF).astype(np.uint8).reshape(h, w * c)
    raw = np.concatenate([np.full((h, 1), 1, np.uint8), sub], axis=1).tobytes()

    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, ct, 0, 0, 0))
                + chunk(b"IDAT", zlib.compress(raw, 7)) + chunk(b"IEND", b""))
    return path


def write_jpg(path, arr, quality=90):
    """arr: uint8 HxWx3 (or HxW), row 0 = top. Encoded by Blender."""
    arr = np.asarray(arr)
    if arr.ndim == 2:
        arr = np.repeat(arr[:, :, None], 3, axis=2)
    h, w, _ = arr.shape
    img = bpy.data.images.new("_tmpjpg", w, h, alpha=False)
    buf = np.ones((h, w, 4), np.float32)
    buf[:, :, :3] = arr[::-1, :, :3].astype(np.float32) / 255.0
    img.pixels.foreach_set(buf.ravel())
    img.file_format = 'JPEG'
    img.filepath_raw = path
    try:
        img.save(filepath=path, quality=quality)
    except TypeError:
        bpy.context.scene.render.image_settings.quality = quality
        img.save()
    bpy.data.images.remove(img)
    return path


def read_image(path):
    """-> float32 HxWx4, row 0 = top."""
    img = bpy.data.images.load(path, check_existing=False)
    w, h = img.size
    buf = np.empty(w * h * 4, np.float32)
    img.pixels.foreach_get(buf)
    bpy.data.images.remove(img)
    return buf.reshape(h, w, 4)[::-1].copy()


def to8(a):
    return (np.clip(a, 0.0, 1.0) * 255.0 + 0.5).astype(np.uint8)


def save_tex(name, arr, fmt="png", quality=90):
    """Save float (0..1) or uint8 array to the model's texture work dir; returns path."""
    if arr.dtype != np.uint8:
        arr = to8(arr)
    p = os.path.join(tex_dir(), "%s.%s" % (name, "jpg" if fmt == "jpg" else "png"))
    if fmt == "jpg":
        write_jpg(p, arr, quality)
    else:
        write_png(p, arr)
    return p


# ----------------------------------------------------------------------------
# numpy texture toolkit
# ----------------------------------------------------------------------------
def box_blur(a, r):
    if r < 1:
        return a
    r = int(r)
    out = a
    for ax in (0, 1):
        pad = [(0, 0)] * out.ndim
        pad[ax] = (r + 1, r)
        c = np.cumsum(np.pad(out, pad, mode="edge"), axis=ax, dtype=np.float64)
        n = out.shape[ax]
        hi = np.take(c, np.arange(2 * r + 1, 2 * r + 1 + n), axis=ax)
        lo = np.take(c, np.arange(0, n), axis=ax)
        out = ((hi - lo) / (2 * r + 1)).astype(np.float32)
    return out


def blur(a, sigma):
    """Approximate gaussian blur (3 box passes)."""
    if sigma <= 0.3:
        return a
    r = max(1, int(round(sigma * 0.9)))
    for _ in range(3):
        a = box_blur(a, r)
    return a


def value_noise(h, w, cell, rng, octaves=4):
    out = np.zeros((h, w), np.float32)
    amp = 1.0; tot = 0.0
    for o in range(octaves):
        c = max(1, int(cell / (2 ** o)))
        gh, gw = h // c + 2, w // c + 2
        g = rng.random((gh, gw)).astype(np.float32)
        up = np.kron(g, np.ones((c, c), np.float32))[:h, :w]
        up = blur(up, c * 0.5)
        out += up * amp; tot += amp; amp *= 0.5
    return out / tot


def normal_from_height(hm, strength=1.0):
    """Height (row 0 = top) -> tangent-space normal map (OpenGL/glTF convention), float 0..1 HxWx3."""
    dx = (np.roll(hm, -1, 1) - np.roll(hm, 1, 1)) * 0.5
    dy = (np.roll(hm, 1, 0) - np.roll(hm, -1, 0)) * 0.5   # +v is up (towards row 0)
    nx = -dx * strength; ny = -dy * strength; nz = np.ones_like(hm)
    l = np.sqrt(nx * nx + ny * ny + nz * nz)
    return np.stack([nx / l * 0.5 + 0.5, ny / l * 0.5 + 0.5, nz / l * 0.5 + 0.5], axis=2).astype(np.float32)


_TEXT_CACHE = {}


def text_mask(s, px, bold=False):
    """Rasterise text with Blender's font engine -> float mask HxW (row 0 = top)."""
    key = (s, int(px), bold)
    if key in _TEXT_CACHE:
        return _TEXT_CACHE[key]
    import blf
    import imbuf
    px = max(6, int(px))
    fid = blf.load(FONT_PATH) if os.path.exists(FONT_PATH) else 0
    if fid < 0:
        fid = 0
    blf.size(fid, px)
    w, h = blf.dimensions(fid, s)
    W, H = int(w + px * 0.5) + 4, int(px * 1.5) + 4
    ib = imbuf.new((W, H))
    with blf.bind_imbuf(fid, ib):
        blf.size(fid, px)
        blf.color(fid, 1, 1, 1, 1)
        for dx in ((0, 1, 2, 3) if bold else (0, 1)):
            blf.position(fid, px * 0.2 + dx * max(0.6, px * 0.028), px * 0.38, 0)
            blf.draw_buffer(fid, s)
    d = os.path.join(WORK_DIR, "_text")
    os.makedirs(d, exist_ok=True)
    p = os.path.join(d, "t_%s.png" % hashlib.md5(repr(key).encode("utf-8")).hexdigest()[:12])
    imbuf.write(ib, filepath=p)
    a = read_image(p)
    m = np.maximum(a[:, :, 3], 0.0) * np.clip(a[:, :, :3].max(axis=2) * 4.0, 0, 1)
    if m.max() < 0.05:
        m = a[:, :, 3]
    ys, xs = np.where(m > 0.05)
    if len(xs):
        m = m[:, max(0, xs.min() - 1):xs.max() + 2]
    _TEXT_CACHE[key] = m.astype(np.float32)
    return _TEXT_CACHE[key]


class Canvas:
    """Float mask painter addressed in world units (x right, y up) over an extent."""

    def __init__(self, w, h, extent):
        self.w, self.h = int(w), int(h)
        self.x0, self.y0, self.x1, self.y1 = extent
        self.sx = self.w / (self.x1 - self.x0)
        self.sy = self.h / (self.y1 - self.y0)

    def new(self, v=0.0):
        return np.full((self.h, self.w), v, np.float32)

    def px(self, x, y):
        return (x - self.x0) * self.sx, (self.y1 - y) * self.sy

    def _win(self, xa, ya, xb, yb, pad=2):
        c0, r0 = self.px(min(xa, xb), max(ya, yb))
        c1, r1 = self.px(max(xa, xb), min(ya, yb))
        c0 = max(0, int(math.floor(c0)) - pad); r0 = max(0, int(math.floor(r0)) - pad)
        c1 = min(self.w, int(math.ceil(c1)) + pad); r1 = min(self.h, int(math.ceil(r1)) + pad)
        return r0, r1, c0, c1

    def _grid(self, r0, r1, c0, c1):
        cols = (np.arange(c0, c1, dtype=np.float32) + 0.5) / self.sx + self.x0
        rows = self.y1 - (np.arange(r0, r1, dtype=np.float32) + 0.5) / self.sy
        return cols[None, :], rows[:, None]

    def rect(self, m, x0, y0, x1, y1, v=1.0, r=0.0, mode="max"):
        """Axis-aligned (rounded) rectangle, antialiased."""
        if x1 < x0: x0, x1 = x1, x0
        if y1 < y0: y0, y1 = y1, y0
        r0, r1, c0, c1 = self._win(x0, y0, x1, y1)
        if r1 <= r0 or c1 <= c0:
            return
        X, Y = self._grid(r0, r1, c0, c1)
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        hx, hy = (x1 - x0) / 2, (y1 - y0) / 2
        r = min(r, hx, hy)
        qx = np.abs(X - cx) - (hx - r); qy = np.abs(Y - cy) - (hy - r)
        d = np.sqrt(np.maximum(qx, 0) ** 2 + np.maximum(qy, 0) ** 2) + np.minimum(np.maximum(qx, qy), 0) - r
        a = np.clip(0.5 - d * self.sx, 0, 1) * v
        self._put(m, r0, r1, c0, c1, a, mode)

    def disc(self, m, x, y, rad, v=1.0, mode="max", inner=0.0):
        r0, r1, c0, c1 = self._win(x - rad, y - rad, x + rad, y + rad)
        if r1 <= r0 or c1 <= c0:
            return
        X, Y = self._grid(r0, r1, c0, c1)
        d = np.sqrt((X - x) ** 2 + (Y - y) ** 2)
        a = np.clip(0.5 - (d - rad) * self.sx, 0, 1)
        if inner > 0:
            a = a * np.clip(0.5 + (d - inner) * self.sx, 0, 1)
        self._put(m, r0, r1, c0, c1, a * v, mode)

    def line(self, m, pts, width, v=1.0, mode="max"):
        hw = width / 2
        for (xa, ya), (xb, yb) in zip(pts[:-1], pts[1:]):
            r0, r1, c0, c1 = self._win(xa - hw, ya - hw, xb + hw, yb + hw)
            r0b, r1b, c0b, c1b = self._win(xa + hw, ya + hw, xb - hw, yb - hw)
            r0, r1, c0, c1 = min(r0, r0b), max(r1, r1b), min(c0, c0b), max(c1, c1b)
            if r1 <= r0 or c1 <= c0:
                continue
            X, Y = self._grid(r0, r1, c0, c1)
            dx, dy = xb - xa, yb - ya
            L2 = dx * dx + dy * dy
            if L2 < 1e-12:
                t = np.zeros_like(X + Y)
            else:
                t = np.clip(((X - xa) * dx + (Y - ya) * dy) / L2, 0, 1)
            d = np.sqrt((X - (xa + t * dx)) ** 2 + (Y - (ya + t * dy)) ** 2)
            a = np.clip(0.5 - (d - hw) * self.sx, 0, 1) * v
            self._put(m, r0, r1, c0, c1, a, mode)

    def poly(self, m, pts, v=1.0, mode="max"):
        xs = [p[0] for p in pts]; ys = [p[1] for p in pts]
        r0, r1, c0, c1 = self._win(min(xs), min(ys), max(xs), max(ys))
        if r1 <= r0 or c1 <= c0:
            return
        X, Y = self._grid(r0, r1, c0, c1)
        X = np.broadcast_to(X, (r1 - r0, c1 - c0)); Y = np.broadcast_to(Y, (r1 - r0, c1 - c0))
        inside = np.zeros(X.shape, bool)
        n = len(pts)
        for i in range(n):
            xa, ya = pts[i]; xb, yb = pts[(i + 1) % n]
            if abs(yb - ya) < 1e-12:
                continue
            cond = ((ya > Y) != (yb > Y)) & (X < (xb - xa) * (Y - ya) / (yb - ya) + xa)
            inside ^= cond
        self._put(m, r0, r1, c0, c1, inside.astype(np.float32) * v, mode)

    def text(self, m, s, x, y, height, v=1.0, anchor="c", rot=0, bold=False, mode="max"):
        """Draw text with cap height ~`height` world units. rot in {0, 90, 180, 270} degrees CCW."""
        px = max(6, int(round(height * self.sy * 1.35)))
        t = text_mask(s, px, bold)
        if rot:
            t = np.rot90(t, k=(rot // 90) % 4)
        th, tw = t.shape
        c, r = self.px(x, y)
        if anchor == "c":
            c0 = int(round(c - tw / 2))
        elif anchor == "l":
            c0 = int(round(c))
        else:
            c0 = int(round(c - tw))
        r0 = int(round(r - th / 2))
        ra, rb = max(0, r0), min(self.h, r0 + th)
        ca, cb = max(0, c0), min(self.w, c0 + tw)
        if rb <= ra or cb <= ca:
            return
        a = t[ra - r0:rb - r0, ca - c0:cb - c0] * v
        self._put(m, ra, rb, ca, cb, a, mode)

    @staticmethod
    def _put(m, r0, r1, c0, c1, a, mode):
        if mode == "max":
            np.maximum(m[r0:r1, c0:c1], a, out=m[r0:r1, c0:c1])
        elif mode == "add":
            m[r0:r1, c0:c1] += a
        elif mode == "erase":
            m[r0:r1, c0:c1] *= (1.0 - a)
        else:
            m[r0:r1, c0:c1] = a


def offset_polyline(pts, d):
    """Offset a 2D polyline sideways by d (miter joins)."""
    P = [Vector(p) for p in pts]
    out = []
    for i, p in enumerate(P):
        if i == 0:
            t = (P[1] - P[0]).normalized(); n = Vector((-t.y, t.x)); out.append(tuple(p + n * d))
        elif i == len(P) - 1:
            t = (P[-1] - P[-2]).normalized(); n = Vector((-t.y, t.x)); out.append(tuple(p + n * d))
        else:
            t1 = (P[i] - P[i - 1]).normalized(); t2 = (P[i + 1] - P[i]).normalized()
            n1 = Vector((-t1.y, t1.x)); n2 = Vector((-t2.y, t2.x))
            b = (n1 + n2)
            if b.length < 1e-9:
                out.append(tuple(p + n1 * d)); continue
            b.normalize()
            out.append(tuple(p + b * (d / max(0.3, b.dot(n1)))))
    return out


def bus(cv, m, pts, n, pitch, width, v=1.0):
    """n parallel traces following a polyline (centred)."""
    for k in range(n):
        d = (k - (n - 1) / 2.0) * pitch
        cv.line(m, offset_polyline(pts, d), width, v)


def lerp3(a, b, t):
    return a[None, None, :] * (1 - t[:, :, None]) + b[None, None, :] * t[:, :, None]


def comp(base, color, mask):
    """Composite a flat colour over an RGB float image using a mask."""
    c = np.asarray(color, np.float32)
    return base * (1 - mask[:, :, None]) + c[None, None, :] * mask[:, :, None]


def pcb_maps(cv, copper, silk, gold, hole=None, ao=None, mask_col="#0E2A22", copper_col="#1B4A38",
             silk_col="#E8ECEF", gold_col="#E2B04A", rng=None, bump=1.0, rough_mask=0.42):
    """Standard PCB map set from masks -> (baseColor, normal, orm) float arrays (row 0 = top)."""
    h, w = copper.shape
    rng = rng or np.random.default_rng(7)
    fibre = value_noise(h, w, 6, rng, 2) * 0.5 + value_noise(h, w, 48, rng, 3) * 0.5
    base = np.zeros((h, w, 3), np.float32) + np.asarray(hexrgb(mask_col), np.float32)[None, None, :]
    base *= (0.9 + 0.2 * fibre)[:, :, None]
    base = comp(base, np.asarray(hexrgb(copper_col), np.float32) * 1.0, copper * 0.95)
    base = comp(base, hexrgb(silk_col), np.clip(silk, 0, 1) * 0.92)
    base = comp(base, hexrgb(gold_col), gold)
    if hole is not None:
        base = comp(base, (0.02, 0.02, 0.02), hole)
    height = copper * 0.6 + np.clip(silk, 0, 1) * 0.35 + gold * 0.45 + fibre * 0.008
    if hole is not None:
        height = height - hole * 1.5
    nrm = normal_from_height(blur(height, 0.7), 1.6 * bump)
    rough = np.full((h, w), rough_mask, np.float32) + (fibre - 0.5) * 0.08 - copper * 0.06
    rough = rough * (1 - silk) + 0.85 * silk
    rough = rough * (1 - gold) + 0.3 * gold
    metal = gold.copy()
    occ = np.ones((h, w), np.float32) if ao is None else np.clip(ao, 0, 1)
    orm = np.stack([occ, np.clip(rough, 0.04, 1), metal], axis=2)
    return base, nrm, orm


def contact_ao(cv, rects, spread, strength=0.55, discs=()):
    """Procedural contact-shadow AO: darkening around component footprints given in world units."""
    m = cv.new(0.0)
    for (x0, y0, x1, y1) in rects:
        cv.rect(m, x0, y0, x1, y1, 1.0)
    for (x, y, r) in discs:
        cv.disc(m, x, y, r, 1.0)
    b = blur(m, spread * cv.sx)
    b2 = blur(m, spread * cv.sx * 0.35)
    return 1.0 - strength * np.clip(b * 0.6 + b2 * 0.6, 0, 1)


def brushed_maps(size, rng, direction="x", strength=1.0, rough=0.34, rough_var=0.12, streak=220):
    """Brushed-metal normal + roughness (anisotropic look) -> (normal, orm)."""
    h = w = size
    n = rng.random((h, w)).astype(np.float32)
    k = max(8, int(streak * size / 1024))
    c = np.cumsum(np.concatenate([n, n[:, :k]], axis=1), axis=1)
    st = (c[:, k:] - c[:, :-k])[:, :w] / k
    st = (st - st.mean()) / (st.std() + 1e-6)
    fine = rng.random((h, 1)).astype(np.float32) - 0.5
    hm = st * 0.5 + fine * 0.8
    if direction == "y":
        hm = hm.T.copy()
    nrm = normal_from_height(hm, 0.55 * strength)
    r = np.clip(rough + hm * rough_var * 0.5, 0.05, 1.0)
    orm = np.stack([np.ones_like(r), r, np.ones_like(r)], axis=2)
    return nrm, orm


# ----------------------------------------------------------------------------
# materials (Principled BSDF only)
# ----------------------------------------------------------------------------
def _gltf_group():
    g = bpy.data.node_groups.get("glTF Material Output")
    if g is None:
        g = bpy.data.node_groups.new("glTF Material Output", "ShaderNodeTree")
        g.interface.new_socket("Occlusion", in_out='INPUT', socket_type='NodeSocketFloat')
        g.nodes.new("NodeGroupInput")
    return g


def _load_img(path, colorspace):
    img = bpy.data.images.load(path, check_existing=True)
    try:
        img.colorspace_settings.name = colorspace
    except Exception:
        pass
    return img


def _principled(m):
    try:
        m.use_nodes = True
    except Exception:
        pass
    nt = m.node_tree
    for n in nt.nodes:
        if n.type == 'BSDF_PRINCIPLED':
            return n
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    b = nt.nodes.new("ShaderNodeBsdfPrincipled")
    nt.links.new(b.outputs[0], out.inputs[0])
    return b


def _add_occlusion(m, img, uv=None, channel='R'):
    nt = m.node_tree
    grp = None
    for n in nt.nodes:
        if n.type == 'GROUP' and n.node_tree and n.node_tree.name == "glTF Material Output":
            grp = n
    if grp is None:
        grp = nt.nodes.new("ShaderNodeGroup"); grp.node_tree = _gltf_group(); grp.location = (300, -400)
    for l in list(grp.inputs["Occlusion"].links):
        nt.links.remove(l)
    tn = nt.nodes.new("ShaderNodeTexImage"); tn.image = img; tn.location = (-300, -700)
    if uv:
        un = nt.nodes.new("ShaderNodeUVMap"); un.uv_map = uv; un.location = (-520, -700)
        nt.links.new(un.outputs[0], tn.inputs[0])
    sep = nt.nodes.new("ShaderNodeSeparateColor"); sep.location = (0, -700)
    nt.links.new(tn.outputs[0], sep.inputs[0])
    nt.links.new(sep.outputs[0], grp.inputs["Occlusion"])
    return tn


def material(name, color=(0.8, 0.8, 0.8, 1.0), metal=0.0, rough=0.5, base=None, normal=None, orm=None,
             nstrength=1.0, emission=None, emit_strength=1.0, alpha=1.0, coat=0.0, coat_rough=0.1,
             ior=None, specular=None, orm_has_ao=False, size=None, double=False):
    """Create (or fetch) a glTF-exportable Principled material. base/normal/orm are image file paths.
    orm image: R = occlusion, G = roughness, B = metalness."""
    key = name
    m = bpy.data.materials.get(key)
    if m is not None:
        return m
    m = bpy.data.materials.new(key)
    b = _principled(m)
    nt = m.node_tree
    if isinstance(color, str):
        color = hexc(color)
    if len(color) == 3:
        color = (*color, 1.0)
    b.inputs["Base Color"].default_value = color
    b.inputs["Metallic"].default_value = metal
    b.inputs["Roughness"].default_value = rough
    if ior is not None:
        b.inputs["IOR"].default_value = ior
    if specular is not None and "Specular IOR Level" in b.inputs:
        b.inputs["Specular IOR Level"].default_value = specular
    if coat > 0 and "Coat Weight" in b.inputs:
        b.inputs["Coat Weight"].default_value = coat
        b.inputs["Coat Roughness"].default_value = coat_rough
    if emission is not None:
        if isinstance(emission, str):
            emission = hexc(emission)
        b.inputs["Emission Color"].default_value = (*emission[:3], 1.0)
        b.inputs["Emission Strength"].default_value = emit_strength
    if alpha < 1.0:
        b.inputs["Alpha"].default_value = alpha
        try:
            m.surface_render_method = 'BLENDED'
        except Exception:
            pass
    maps = []
    try:
        m.use_backface_culling = not double
    except Exception:
        pass
    uvn = None
    if base or normal or orm:
        uvn = nt.nodes.new("ShaderNodeUVMap"); uvn.uv_map = "UVMap"; uvn.location = (-900, 0)
    if base:
        tn = nt.nodes.new("ShaderNodeTexImage"); tn.image = _load_img(base, "sRGB"); tn.location = (-400, 300)
        nt.links.new(uvn.outputs[0], tn.inputs[0])
        nt.links.new(tn.outputs["Color"], b.inputs["Base Color"])
        maps.append("baseColor"); size = size or tuple(tn.image.size)
    if normal:
        tn = nt.nodes.new("ShaderNodeTexImage"); tn.image = _load_img(normal, "Non-Color"); tn.location = (-600, -300)
        nt.links.new(uvn.outputs[0], tn.inputs[0])
        nm = nt.nodes.new("ShaderNodeNormalMap"); nm.location = (-250, -300)
        nm.inputs["Strength"].default_value = nstrength
        nt.links.new(tn.outputs["Color"], nm.inputs["Color"])
        nt.links.new(nm.outputs["Normal"], b.inputs["Normal"])
        maps.append("normal"); size = size or tuple(tn.image.size)
    if orm:
        img = _load_img(orm, "Non-Color")
        tn = nt.nodes.new("ShaderNodeTexImage"); tn.image = img; tn.location = (-600, 0)
        nt.links.new(uvn.outputs[0], tn.inputs[0])
        sep = nt.nodes.new("ShaderNodeSeparateColor"); sep.location = (-250, 0)
        nt.links.new(tn.outputs["Color"], sep.inputs[0])
        nt.links.new(sep.outputs[1], b.inputs["Roughness"])
        nt.links.new(sep.outputs[2], b.inputs["Metallic"])
        maps.append("metallicRoughness"); size = size or tuple(img.size)
        if orm_has_ao:
            grp = nt.nodes.new("ShaderNodeGroup"); grp.node_tree = _gltf_group(); grp.location = (300, -400)
            nt.links.new(sep.outputs[0], grp.inputs["Occlusion"])
            maps.append("occlusion")
    if maps:
        _TEX[key] = {"name": key, "maps": maps, "size": [int(size[0]), int(size[1])]}
    return m


def assign(ob, mat):
    me = ob.data
    me.materials.clear()
    me.materials.append(mat)
    return ob


def tex_material(name, base=None, normal=None, orm=None, base_fmt="jpg", orm_has_ao=False, normal_fmt="png", **kw):
    """Save float arrays as textures and build a material from them."""
    bp = save_tex(name + "_base", base, base_fmt) if base is not None else None
    np_ = save_tex(name + "_normal", normal, normal_fmt, 93) if normal is not None else None
    op = save_tex(name + "_orm", orm, "png") if orm is not None else None
    return material(name, base=bp, normal=np_, orm=op, orm_has_ao=orm_has_ao, **kw)


# ----------------------------------------------------------------------------
# AO baking (Cycles, CPU)
# ----------------------------------------------------------------------------
def bake_ao(ob, size=1024, samples=24, isolate=True, distance=0.12, uv="UVAO", gamma=1.0, floor=0.0):
    """Bake ambient occlusion of `ob` into a second UV set and wire it as glTF occlusion on
    per-part copies of its materials. Returns the image path."""
    t = time.time()
    size = texsize(size)
    sc = bpy.context.scene
    me = ob.data
    if me.uv_layers.get("UVMap") is None:
        me.uv_layers.new(name="UVMap")
    uv_smart(ob, uv)
    me = ob.data
    me.uv_layers.active = me.uv_layers[uv]
    me.uv_layers[uv].active_render = True
    valid = [sl.material for sl in ob.material_slots if sl.material is not None]
    if not valid:
        return None
    for sl in ob.material_slots:
        if sl.material is None:
            sl.material = valid[0]
    # per-part material copies
    for i, slot in enumerate(ob.material_slots):
        if slot.material is None:
            continue
        nm = "%s.%s" % (slot.material.name, ob.name)
        cp = bpy.data.materials.get(nm)
        if cp is None:
            cp = slot.material.copy(); cp.name = nm
            if slot.material.name in _TEX:
                d = dict(_TEX[slot.material.name]); d["name"] = nm; d["maps"] = list(d["maps"]); _TEX[nm] = d
        slot.material = cp
    img = bpy.data.images.new("_bake_" + ob.name, size, size, alpha=False)
    img.colorspace_settings.name = "Non-Color"
    nodes = []
    for slot in ob.material_slots:
        nt = slot.material.node_tree
        n = nt.nodes.new("ShaderNodeTexImage"); n.image = img
        for x in nt.nodes:
            x.select = False
        n.select = True; nt.nodes.active = n
        nodes.append((nt, n))
    hidden = []
    if isolate:
        for o in sc.objects:
            if o is not ob and not o.hide_render:
                o.hide_render = True; hidden.append(o)
    sc.render.engine = 'CYCLES'
    try:
        sc.cycles.device = 'CPU'
    except Exception:
        pass
    sc.cycles.samples = samples
    sc.cycles.use_denoising = False
    if sc.world is None:
        sc.world = bpy.data.worlds.new("World")
    try:
        sc.world.light_settings.distance = distance
    except Exception:
        pass
    sc.render.bake.margin = 6
    sc.render.bake.use_clear = True
    for o in bpy.context.view_layer.objects:
        o.select_set(False)
    ob.select_set(True)
    bpy.context.view_layer.objects.active = ob
    bpy.ops.object.bake(type='AO')
    ob.select_set(False)
    buf = np.empty(size * size * 4, np.float32)
    img.pixels.foreach_get(buf)
    a = buf.reshape(size, size, 4)[::-1, :, 0].copy()
    a = blur(a, 1.2)
    a = np.clip(a, 0, 1) ** gamma
    a = floor + (1 - floor) * a
    for nt, n in nodes:
        nt.nodes.remove(n)
    bpy.data.images.remove(img)
    for o in hidden:
        o.hide_render = False
    p = save_tex("ao_" + ob.name, a, "jpg", 88)
    aimg = _load_img(p, "Non-Color")
    for slot in ob.material_slots:
        _add_occlusion(slot.material, aimg, uv=uv)
        d = _TEX.setdefault(slot.material.name, {"name": slot.material.name, "maps": [], "size": [size, size]})
        if "occlusion" not in d["maps"]:
            d["maps"].append("occlusion")
    me = ob.data
    me.uv_layers.active = me.uv_layers["UVMap"]
    me.uv_layers["UVMap"].active_render = True
    log("AO bake %s %dpx in %.1fs" % (ob.name, size, time.time() - t))
    return p


# ----------------------------------------------------------------------------
# parts, normalisation, export
# ----------------------------------------------------------------------------
def bl2gl(v):
    return [float(v[0]), float(v[2]), float(-v[1])]


def gl2bl(v):
    return Vector((v[0], -v[2], v[1]))


def part(ob, order, label_zh, label_en, explode=(0, 0, 0), micro=False):
    """Tag a top-level object as a model part. `explode` is given in Blender axes / authoring units."""
    ob["explode"] = [float(explode[0]), float(explode[1]), float(explode[2])]   # converted in normalise()
    ob["order"] = int(order)
    ob["label_zh"] = label_zh
    ob["label_en"] = label_en
    if micro:
        ob["micro"] = True
    ob["pk_part"] = 1
    return ob


def parts_list():
    return sorted([o for o in bpy.context.scene.objects if o.parent is None and "pk_part" in o.keys()], key=lambda o: o["order"])


def _children_recursive(o):
    out = []
    for c in o.children:
        out.append(c); out += _children_recursive(c)
    return out


def world_bounds(objs=None, skip_micro=True):
    update()
    lo = Vector((1e18,) * 3); hi = Vector((-1e18,) * 3)
    objs = objs or [o for o in bpy.context.scene.objects]
    for o in objs:
        if o.type != 'MESH':
            continue
        if skip_micro:
            p = o
            mic = False
            while p is not None:
                if p.get("micro"):
                    mic = True
                p = p.parent
            if mic:
                continue
        mw = o.matrix_world
        co = np.empty(len(o.data.vertices) * 3, np.float32)
        o.data.vertices.foreach_get("co", co)
        if not len(co):
            continue
        co = co.reshape(-1, 3)
        M = np.array(mw)
        w = co @ M[:3, :3].T + M[:3, 3]
        mn = w.min(axis=0); mx = w.max(axis=0)
        for i in range(3):
            lo[i] = min(lo[i], mn[i]); hi[i] = max(hi[i], mx[i])
    return lo, hi


def normalise(scale_to=1.0):
    """Scale the whole scene so the largest dimension is `scale_to`, centre X/Y, base at z=0.
    Returns (factor, real_size_mm in glTF axis order)."""
    lo, hi = world_bounds()
    size = hi - lo
    f = scale_to / max(size)
    done = set()
    for o in bpy.context.scene.objects:
        if o.type == 'MESH' and o.data.name not in done:
            done.add(o.data.name)
            o.data.transform(Matrix.Scale(f, 4))
            if o.data.shape_keys:
                pass
        o.location = o.location * f
    cx, cy = (lo.x + hi.x) / 2 * f, (lo.y + hi.y) / 2 * f
    for o in bpy.context.scene.objects:
        if o.parent is None:
            o.location = o.location - Vector((cx, cy, lo.z * f))
        if "explode" in o.keys():
            e = o["explode"]
            o["explode"] = [e[0] * f, e[1] * f, e[2] * f]
    update()
    global NORM
    NORM = (f, Vector((cx, cy, lo.z * f)))
    return f, [round(size.x, 2), round(size.z, 2), round(size.y, 2)]


NORM = (1.0, Vector((0, 0, 0)))


def model_pt(p):
    """Authoring-space point (Blender axes, mm) -> normalised model space in glTF axes."""
    f, off = NORM
    v = Vector(p) * f - off
    return [round(v.x, 5), round(v.z, 5), round(-v.y, 5)]


def finalise_extras():
    """Convert `explode` to glTF axes, round, and drop internal keys."""
    for o in bpy.context.scene.objects:
        if "explode" in o.keys():
            o["explode"] = [round(v, 5) for v in bl2gl(o["explode"])]
        if "pk_part" in o.keys():
            del o["pk_part"]


def lod_reduce(target_ratio, full_tris, min_tris=100):
    """Decimate unique heavy meshes so the scene lands near target_ratio * full_tris."""
    update()
    cur = scene_tris()
    target = full_tris * target_ratio
    if cur <= target * 1.08:
        return cur
    ratio = max(0.12, target / cur)
    seen = {}
    for o in list(bpy.context.scene.objects):
        if o.type != 'MESH' or o.data.shape_keys is not None:
            continue
        if o.data.name in seen:
            o.data = seen[o.data.name]
            continue
        if tri_count(o.data) < min_tris:
            seen[o.data.name] = o.data
            continue
        users = [u for u in bpy.context.scene.objects if u.type == 'MESH' and u.data == o.data]
        old_name = o.data.name
        if len(users) > 1:
            tmp = o.data.copy()
            o.data = tmp
        decimate(o, ratio)
        shade(o, 40)
        for u in users:
            u.data = o.data
        seen[old_name] = o.data
        seen[o.data.name] = o.data
    return scene_tris()


def scene_tris():
    return sum(tri_count(o.data) for o in bpy.context.scene.objects if o.type == 'MESH')


def export_glb(path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    for o in bpy.context.view_layer.objects:
        o.select_set(False)
    kw = dict(filepath=path, export_format='GLB', export_yup=True, export_apply=False, export_extras=True,
              export_cameras=False, export_lights=False, export_tangents=False, export_texcoords=True,
              export_normals=True, export_materials='EXPORT', export_image_format='AUTO', export_jpeg_quality=90,
              export_animations=True, export_animation_mode='NLA_TRACKS', export_force_sampling=True,
              export_frame_range=False, export_anim_slide_to_zero=True, export_optimize_animation_size=True,
              export_optimize_animation_keep_anim_armature=True, export_optimize_animation_keep_anim_object=True,
              export_skins=True, export_def_bones=False, export_morph=True, export_morph_normal=True,
              export_morph_tangent=False, export_morph_animation=True, export_reset_pose_bones=True,
              export_rest_position_armature=True, export_all_influences=False, export_influence_nb=4,
              export_vertex_color='NONE', use_selection=False, use_visible=False, export_shared_accessors=False,
              export_try_sparse_sk=False)
    try:
        bpy.ops.export_scene.gltf(**kw)
    except TypeError as e:
        log("export retry without optional args:", e)
        for k in ("export_shared_accessors", "export_try_sparse_sk", "export_vertex_color", "export_rest_position_armature"):
            kw.pop(k, None)
        bpy.ops.export_scene.gltf(**kw)
    return path


# ----------------------------------------------------------------------------
# GLB inspection (shared with the manifest writer)
# ----------------------------------------------------------------------------
def glb_json(path):
    with open(path, "rb") as f:
        d = f.read()
    magic, ver, total = struct.unpack_from("<4sII", d, 0)
    assert magic == b"glTF"
    ln, typ = struct.unpack_from("<I4s", d, 12)
    return json.loads(d[20:20 + ln].decode("utf-8")), len(d)


def glb_stats(path):
    g, size = glb_json(path)
    acc = g.get("accessors", [])
    mesh_tris = []
    for m in g.get("meshes", []):
        t = 0
        for p in m["primitives"]:
            if p.get("mode", 4) != 4:
                continue
            t += (acc[p["indices"]]["count"] if "indices" in p else acc[p["attributes"]["POSITION"]]["count"]) // 3
        mesh_tris.append(t)
    tris = sum(mesh_tris[n["mesh"]] for n in g.get("nodes", []) if "mesh" in n)
    morphs = {}
    for n in g.get("nodes", []):
        if "mesh" in n:
            m = g["meshes"][n["mesh"]]
            tn = (m.get("extras") or {}).get("targetNames")
            if tn:
                morphs[n.get("name", m.get("name"))] = tn
    anims = [a.get("name", "") for a in g.get("animations", [])]
    mats = [m.get("name", "") for m in g.get("materials", [])]
    return {"tris": tris, "sizeBytes": size, "morphs": morphs, "animations": anims, "materials": mats,
            "meshes": len(g.get("meshes", [])), "nodes": len(g.get("nodes", [])), "images": len(g.get("images", []))}


def sha256_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        h.update(f.read().replace(b"\r\n", b"\n"))
    return h.hexdigest()


def common_sha():
    h = hashlib.sha256()
    for fn in ("pk_common.py", "pk_parts.py", "pk_anim.py", "pk_char.py"):
        with open(os.path.join(HERE, fn), "rb") as f:
            h.update(f.read().replace(bytes([13, 10]), bytes([10])))
    return h.hexdigest()


def license_block(script_rel):
    return {"type": "original", "spdx": "CC0-1.0", "author": "Pikara Science contributors (procedurally generated)",
            "source": script_rel, "acquired": BUILD_DATE,
            "proof": "generated locally by the script above; no third-party assets"}


def update_manifest(fn):
    os.makedirs(MODELS_DIR, exist_ok=True)
    man = {"version": 1, "models": {}, "hdri": {}}
    if os.path.exists(MANIFEST):
        try:
            with open(MANIFEST, "r", encoding="utf-8") as f:
                man = json.load(f)
        except Exception:
            pass
    man.setdefault("version", 1); man.setdefault("models", {}); man.setdefault("hdri", {})
    fn(man)
    tmp = MANIFEST + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        json.dump(man, f, ensure_ascii=False, indent=1)
        f.write("\n")
    os.replace(tmp, MANIFEST)


# ----------------------------------------------------------------------------
# thumbnails (rendered from the re-imported GLB = what three.js will get)
# ----------------------------------------------------------------------------
def _setup_world(hdri="studio_dark_gold", strength=1.0, bg="#0B0F1A"):
    sc = bpy.context.scene
    w = bpy.data.worlds.new("pkworld")
    sc.world = w
    try:
        w.use_nodes = True
    except Exception:
        pass
    nt = w.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputWorld")
    bgl = nt.nodes.new("ShaderNodeBackground")
    bgc = nt.nodes.new("ShaderNodeBackground")
    mix = nt.nodes.new("ShaderNodeMixShader")
    lp = nt.nodes.new("ShaderNodeLightPath")
    bgc.inputs[0].default_value = hexc(bg)
    bgc.inputs[1].default_value = 1.0
    p = os.path.join(HDRI_DIR, hdri + ".hdr")
    if os.path.exists(p):
        env = nt.nodes.new("ShaderNodeTexEnvironment")
        env.image = bpy.data.images.load(p, check_existing=True)
        nt.links.new(env.outputs[0], bgl.inputs[0])
        bgl.inputs[1].default_value = strength
    else:
        bgl.inputs[0].default_value = (0.25, 0.26, 0.3, 1)
        bgl.inputs[1].default_value = strength
    nt.links.new(lp.outputs["Is Camera Ray"], mix.inputs[0])
    nt.links.new(bgl.outputs[0], mix.inputs[1])
    nt.links.new(bgc.outputs[0], mix.inputs[2])
    nt.links.new(mix.outputs[0], out.inputs[0])


def _apply_ao_preview(strength=0.85):
    """three.js applies aoMap; Blender ignores the glTF occlusion socket. Multiply it into base colour
    in the preview scene so thumbnails are representative."""
    for m in bpy.data.materials:
        if not m.node_tree:
            continue
        nt = m.node_tree
        grp = None
        for n in nt.nodes:
            if n.type == 'GROUP' and n.node_tree and "glTF" in n.node_tree.name and "Occlusion" in n.inputs and n.inputs["Occlusion"].links:
                grp = n
        b = None
        for n in nt.nodes:
            if n.type == 'BSDF_PRINCIPLED':
                b = n
        if grp is None or b is None:
            continue
        src = grp.inputs["Occlusion"].links[0].from_socket
        mixn = nt.nodes.new("ShaderNodeMix"); mixn.data_type = 'RGBA'; mixn.blend_type = 'MULTIPLY'
        mixn.inputs[0].default_value = strength
        bc = b.inputs["Base Color"]
        if bc.links:
            nt.links.new(bc.links[0].from_socket, mixn.inputs[6])
        else:
            mixn.inputs[6].default_value = bc.default_value
        nt.links.new(src, mixn.inputs[7])
        nt.links.new(mixn.outputs[2], bc)


def _frame_camera(cam, lo, hi, az, el, margin=1.12, target=None, dist=None):
    sc = bpy.context.scene
    c = (lo + hi) / 2 if target is None else Vector(target)
    a, e = math.radians(az), math.radians(el)
    d = Vector((math.sin(a) * math.cos(e), -math.cos(a) * math.cos(e), math.sin(e)))
    rot = d.to_track_quat('Z', 'Y')
    cam.rotation_euler = rot.to_euler()
    if dist is None:
        aspect = sc.render.resolution_x / sc.render.resolution_y
        hfov = cam.data.angle
        tx = math.tan(hfov / 2); ty = tx / aspect
        R = rot.to_matrix()
        right, up = R.col[0], R.col[1]
        need = 0.0
        for ix in (lo.x, hi.x):
            for iy in (lo.y, hi.y):
                for iz in (lo.z, hi.z):
                    p = Vector((ix, iy, iz)) - c
                    depth = p.dot(d)
                    need = max(need, abs(p.dot(right)) / tx * margin + depth, abs(p.dot(up)) / ty * margin + depth)
        dist = need
    cam.location = c + d * dist
    return dist


def render_views(glb, model_id, views, res=(960, 540), hdri="studio_dark_gold", out_dir=None, prefix=None):
    """Import `glb` into a fresh scene and render the requested views. Returns {view: relative path}."""
    out_dir = out_dir or THUMBS_DIR
    os.makedirs(out_dir, exist_ok=True)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc = bpy.context.scene
    bpy.ops.import_scene.gltf(filepath=glb)
    update()
    engine = os.environ.get("PK_THUMB_ENGINE", "EEVEE")
    sc.render.resolution_x, sc.render.resolution_y = res
    sc.render.resolution_percentage = 100
    sc.render.image_settings.file_format = 'PNG'
    sc.render.film_transparent = False
    if engine == "CYCLES":
        sc.render.engine = 'CYCLES'
        sc.cycles.device = 'CPU'; sc.cycles.samples = 48; sc.cycles.use_denoising = True
    else:
        sc.render.engine = 'BLENDER_EEVEE'
        ee = sc.eevee
        for k, v in (("taa_render_samples", 48), ("use_raytracing", True), ("use_shadows", True), ("use_gtao", True)):
            try:
                setattr(ee, k, v)
            except Exception:
                pass
        try:
            ee.ray_tracing_options.resolution_scale = '1'
        except Exception:
            pass
    try:
        sc.view_settings.view_transform = 'AgX'
        sc.view_settings.look = 'AgX - Punchy'
    except Exception:
        pass
    _setup_world(hdri, 1.0)
    _apply_ao_preview()
    cam_d = bpy.data.cameras.new("cam"); cam_d.lens = 70; cam_d.sensor_width = 36
    cam_d.clip_start = 0.005; cam_d.clip_end = 100
    cam = bpy.data.objects.new("cam", cam_d); sc.collection.objects.link(cam); sc.camera = cam
    key_d = bpy.data.lights.new("key", 'AREA'); key_d.size = 1.6; key_d.energy = 55; key_d.color = (1.0, 0.97, 0.93)
    key = bpy.data.objects.new("key", key_d); sc.collection.objects.link(key)
    rim_d = bpy.data.lights.new("rim", 'AREA'); rim_d.size = 1.0; rim_d.energy = 45; rim_d.color = (1.0, 0.78, 0.4)
    rim = bpy.data.objects.new("rim", rim_d); sc.collection.objects.link(rim)
    tops = {o.name: o for o in sc.objects if o.parent is None and o.type in ('MESH', 'EMPTY', 'ARMATURE')}
    # glTF importer may wrap; collect objects carrying "explode"
    all_parts = [o for o in sc.objects if "explode" in o.keys()]
    rest = {o.name: o.location.copy() for o in all_parts}
    rest_scale = {o.name: o.scale.copy() for o in sc.objects}
    result = {}
    for vname, v in views.items():
        parts = [o for o in all_parts if o.parent is None or v.get("deep")]
        for o in all_parts:
            o.location = rest[o.name]
        for o in sc.objects:
            if o.name in rest_scale:
                o.scale = rest_scale[o.name]
            if o.type in ('MESH', 'EMPTY'):
                o.hide_render = False
        ex = v.get("explode", 0.0)
        if ex:
            for o in parts:
                o.location = rest[o.name] + gl2bl(o["explode"]) * ex
        only = v.get("only")
        if only:
            keep = set()
            for o in sc.objects:
                p = o
                while p is not None:
                    if p.name in only:
                        keep.add(o.name)
                    p = p.parent
            for o in sc.objects:
                if o.type == 'MESH' and o.name not in keep:
                    o.hide_render = True
        for nm, s in (v.get("scale") or {}).items():
            if nm in sc.objects:
                sc.objects[nm].scale = Vector(rest_scale[nm]) * s
        clip = v.get("clip")
        if clip:
            _solo_clip(clip, v.get("t", 0.5))
        else:
            _solo_clip(None, 0)
        update()
        objs = [o for o in sc.objects if o.type == 'MESH' and not o.hide_render]
        lo, hi = world_bounds(objs, skip_micro=not bool(only))
        tgt = v.get("target")
        tgt_bl = gl2bl(tgt) if tgt is not None else None
        d = _frame_camera(cam, lo, hi, v.get("az", 35), v.get("el", 28), v.get("margin", 1.12), tgt_bl, v.get("dist"))
        c = (lo + hi) / 2 if tgt_bl is None else tgt_bl
        span = max(hi - lo) if v.get("dist") is None else v.get("dist") * 0.6
        a = math.radians(v.get("az", 35) + 40)
        kd = Vector((math.sin(a) * 0.6, -math.cos(a) * 0.6, 0.85 if v.get("el", 28) >= 0 else -0.85)).normalized()
        key.location = c + kd * span * 2.2
        key.rotation_euler = kd.to_track_quat('Z', 'Y').to_euler()
        key_d.size = span * 1.5; key_d.energy = 26 * span * span * v.get("key", 1.0)
        a2 = math.radians(v.get("az", 35) + 200)
        rd = Vector((math.sin(a2) * 0.8, -math.cos(a2) * 0.8, 0.45)).normalized()
        rim.location = c + rd * span * 2.2
        rim.rotation_euler = rd.to_track_quat('Z', 'Y').to_euler()
        rim_d.size = span * 0.9; rim_d.energy = 22 * span * span * v.get("rim", 1.0)
        fn = "%s_%s.png" % (prefix or model_id, vname)
        sc.render.filepath = os.path.join(out_dir, fn)
        bpy.ops.render.render(write_still=True)
        result[vname] = "thumbs/" + fn
        log("thumb", fn)
    return result


def _solo_clip(name, t):
    sc = bpy.context.scene
    for idb in list(bpy.data.objects) + list(bpy.data.shape_keys):
        ad = idb.animation_data
        if not ad:
            continue
        ad.action = None
        for tr in ad.nla_tracks:
            tr.mute = (tr.name != name)
            tr.is_solo = False
    if name:
        fr = None
        for idb in list(bpy.data.objects) + list(bpy.data.shape_keys):
            ad = idb.animation_data
            if not ad:
                continue
            for tr in ad.nla_tracks:
                if tr.name == name and tr.strips:
                    s = tr.strips[0]
                    fr = s.frame_start + (s.frame_end - s.frame_start) * t
        sc.frame_set(int(round(fr if fr is not None else 0)))
    else:
        sc.frame_set(0)
        for o in bpy.data.objects:
            if o.type == 'ARMATURE':
                for pb in o.pose.bones:
                    pb.rotation_quaternion = (1, 0, 0, 0); pb.location = (0, 0, 0); pb.scale = (1, 1, 1)
        for k in bpy.data.shape_keys:
            for kb in k.key_blocks:
                kb.value = 0.0


# ----------------------------------------------------------------------------
# model driver
# ----------------------------------------------------------------------------
def run_model(model_id, build, title_zh, category, script_file, views, seed=1, ao=None, allow_overlap=(),
              mounts=None, lod_ratio=0.3, notes=None, thumb_keys=None, extra_manifest=None):
    """build(lod) must create the scene (authoring units) and tag parts with part().
    ao: {part_name: texture_size} parts to AO-bake. mounts: callable(factor, offset) or dict in glTF units."""
    global LOD, MODEL_ID
    MODEL_ID = model_id
    t_start = time.time()
    os.makedirs(MODELS_DIR, exist_ok=True)
    out = {}
    info = {}
    full_tris = None
    fast = os.environ.get("PK_FAST") == "1"
    for lod in ((0,) if fast else (0, 1)):
        LOD = lod
        reset_scene()
        np.random.seed(seed)
        ctx = build(lod) or {}
        if ctx.get("normalise", True):
            f, real = normalise(1.0)
        else:
            f, real = 1.0, ctx.get("realSizeMm", [0, 0, 0])
        if lod == 0:
            info["factor"] = f; info["real"] = ctx.get("realSizeMm", real)
            lo, hi = world_bounds()
            info["bounds"] = {"min": [round(v, 5) for v in (lo.x, lo.z, -hi.y)], "max": [round(v, 5) for v in (hi.x, hi.z, -lo.y)]}
            info["parts"] = []
            if callable(mounts):
                info["mounts"] = mounts(f, ctx)
            else:
                info["mounts"] = mounts or {}
            full_tris = scene_tris()
        else:
            lod_reduce(lod_ratio, full_tris)
        for name, size in (ao or {}).items():
            ob = bpy.data.objects.get(name)
            if ob is not None and ob.type == 'MESH':
                bake_ao(ob, size=size, samples=24 if lod == 0 else 12, distance=ctx.get("ao_distance", 0.12))
        finalise_extras()
        if lod == 0:
            for o in sorted([o for o in bpy.context.scene.objects if "order" in o.keys() and (o.parent is None or o.parent.type == 'ARMATURE')],
                            key=lambda o: (o["order"], o.name)):
                info["parts"].append({"name": o.name, "label_zh": o["label_zh"], "label_en": o["label_en"],
                                      "explode": list(o["explode"]), "order": int(o["order"]), "micro": bool(o.get("micro", False))})
            info["textures"] = [dict(v) for k, v in sorted(_TEX.items()) if bpy.data.materials.get(k) and bpy.data.materials[k].users > 0]
        path = os.path.join(MODELS_DIR, "%s%s.glb" % (model_id, "" if lod == 0 else ".lod1"))
        export_glb(path)
        out[lod] = glb_stats(path)
        log("exported", os.path.basename(path), out[lod]["tris"], "tris", "%.2f MB" % (out[lod]["sizeBytes"] / 1e6))
    LOD = 0
    glb0 = os.path.join(MODELS_DIR, model_id + ".glb")
    thumbs = {}
    if os.environ.get("PK_NO_THUMBS") != "1" and not fast:
        thumbs = render_views(glb0, model_id, views)
        try:
            render_views(os.path.join(MODELS_DIR, model_id + ".lod1.glb"), model_id, {"lod1": dict(list(views.values())[0])},
                         out_dir=os.path.join(WORK_DIR, model_id), res=(640, 360))
        except Exception as e:
            log("lod1 preview failed:", e)
    if fast:
        only = os.environ.get("PK_VIEWS")
        if only:
            views = {k: v for k, v in views.items() if k in only.split(",")}
        render_views(os.path.join(MODELS_DIR, model_id + ".glb"), model_id, views, out_dir=os.path.join(WORK_DIR, model_id))
        return None
    script_rel = "assets3d/blender/" + os.path.basename(script_file)
    s0 = out[0]
    entry = {
        "file": model_id + ".glb",
        "lods": [{"level": 1, "file": model_id + ".lod1.glb", "tris": out[1]["tris"], "sizeBytes": out[1]["sizeBytes"]}],
        "title_zh": title_zh, "category": category, "tris": s0["tris"], "sizeBytes": s0["sizeBytes"],
        "bounds": info["bounds"], "realSizeMm": info["real"], "unitScale": round(info["factor"], 8),
        "parts": info["parts"], "animations": s0["animations"], "morphs": s0["morphs"], "mounts": info["mounts"],
        "allowOverlap": [list(p) for p in allow_overlap],
        "materials": s0["materials"], "textures": info["textures"],
        "thumbnails": {k: thumbs[k] for k in (thumb_keys or thumbs.keys()) if k in thumbs},
        "generator": {"tool": "Blender " + bpy.app.version_string.split(" ")[0], "script": script_rel,
                      "scriptSha256": sha256_file(script_file), "commonSha256": common_sha(),
                      "seed": seed, "buildSeconds": round(time.time() - t_start, 1)},
        "license": license_block(script_rel),
    }
    if notes:
        entry["notes"] = notes
    if extra_manifest:
        entry.update(extra_manifest)

    def upd(man):
        man["models"][model_id] = entry
    update_manifest(upd)
    print("PK_RESULT " + json.dumps({"id": model_id, "tris": s0["tris"], "lod1": out[1]["tris"], "bytes": s0["sizeBytes"],
                                     "lod1Bytes": out[1]["sizeBytes"], "seconds": round(time.time() - t_start, 1)}))
    return entry
