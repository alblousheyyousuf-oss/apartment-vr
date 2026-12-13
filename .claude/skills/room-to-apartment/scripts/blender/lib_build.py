"""Helpers for building new spaces around an existing room while keeping the fixed rules of room-to-apartment.

A version script looks like this (one space per version). Values in <> come from your project; the house style
(lens, eye height, look, ceiling, plan cut, collection numbering, light temperature) comes from the original
room through analyze_design.py -> style.json:

    import sys; sys.path.insert(0, '<skill>/scripts/blender')
    import lib_build as B
    B.open_version(sys.argv[1])                     # previous version, e.g. <Project>_v02.blend
    B.use_style('<analysis_dir>/style.json')        # written by analyze_design.py from the original room
    C = B.space('<Space>')                          # numbered after the room's own collections when it numbers them
    H = B.STYLE['ceiling_height_m']
    B.wall('<Space>_Wall_N', <x0>, <x1>, <y0>, <y1>, 0, H, B.mat('<existing material code>'), C)
    B.inst('<existing object>', '<Space>_<Element>_2', C, offset=(<dx>, 0, 0))   # repeats are linked duplicates
    B.camera('CAM_<NN>_<Space>_Perspective', (<x>, <y>), <yaw>, coll=B.space('Cameras'))   # room's lens + eye height
    B.save_version(sys.argv[2])                     # e.g. <Project>_v03.blend

Rules this module enforces:
  - mat() only returns materials that already exist; a new one needs approve_new_material(code, reason) first,
    which records the exception on the scene (audit_version.py reads it).
  - inst()/group() make linked duplicates (shared mesh data) so repeats stay instances.
  - nothing here edits existing objects; audit_version.py proves it after each version.
"""
import os
import sys
from math import radians

import bpy
import bmesh
from mathutils import Vector, Matrix

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib_room import box, soft_box, lathe, aim, MB  # noqa: E402,F401  (re-exported for build scripts)
from lib_room import light as _light  # noqa: E402

APPROVED_KEY = 'approved_new_materials'
STYLE = {}      # the original room's house style (style.json from analyze_design.py); empty until use_style()


def use_style(path):
    """Load the house style written by analyze_design.py (style.json, or design_language.json's 'style')."""
    import json
    d = json.load(open(path, encoding='utf-8'))
    STYLE.clear()
    STYLE.update(d.get('style', d))
    return STYLE


def _style(key, fallback=None, what=''):
    v = STYLE.get(key)
    if v is None:
        if fallback is None:
            raise ValueError('no %s: run analyze_design.py on the original room and call use_style(), or pass it in' % (what or key))
        print('[lib_build] %s not in the room style, using %s' % (key, fallback), flush=True)
        return fallback
    return v


# ------------------------------------------------------------------ files
def open_version(path):
    bpy.ops.wm.open_mainfile(filepath=os.path.abspath(path))
    return bpy.context.scene


def save_version(path, compress=True):
    """Save the next version (never overwrite the previous one). Keep the user's Blender version in mind:
    a file saved by a newer Blender does not open in an older one (see SKILL.md, mistakes)."""
    path = os.path.abspath(path)
    assert not os.path.exists(path) or path.endswith('_wip.blend'), 'refusing to overwrite ' + path
    bpy.ops.wm.save_as_mainfile(filepath=path, compress=compress)
    print('SAVED', path, 'with Blender', bpy.app.version_string, flush=True)


# ------------------------------------------------------------------ collections
def space(name, parent=None, number=None):
    """Get or create the collection of one space, linked under the scene root by default.
    If the original room numbers its collections (style 'collections_numbered'), a new space gets the next free
    number in the same width (مثال من مشروع الشقة: room had 01_..13_ -> '14_Living'); number=False keeps the name as given."""
    import re
    if number is None:
        number = bool(STYLE.get('collections_numbered')) and not re.match(r'^\d+_', name)
    if number:
        existing = [c for c in bpy.data.collections if re.sub(r'^\d+_', '', c.name) == name]
        if existing:
            return existing[0]
        used = [int(m.group(1)) for c in bpy.data.collections for m in [re.match(r'^(\d+)_', c.name)] if m]
        width = STYLE.get('collection_number_width') or 2
        name = '%0*d_%s' % (width, (max(used) + 1) if used else 1, name)
    c = bpy.data.collections.get(name)
    if c is None:
        c = bpy.data.collections.new(name)
        (parent or bpy.context.scene.collection).children.link(c)
    return c


# ------------------------------------------------------------------ materials: reuse the existing datablocks
def mat(code):
    """Existing material by code: 'M_Wood_Walnut_Veneer' or 'Wood_Walnut_Veneer'. Never creates or copies."""
    name = code if code.startswith('M_') else 'M_' + code
    m = bpy.data.materials.get(name)
    if m is None:
        near = [x.name for x in bpy.data.materials if name[2:].split('_')[0].lower() in x.name.lower()][:8]
        raise KeyError('material %s is not in the design. Use an existing one (%s) or ask the user for an exception, '
                       'then call approve_new_material().' % (name, ', '.join(near) or 'see analyze_design.py'))
    return m


def approve_new_material(code, reason):
    """Record a user-approved exception before creating a new material (e.g. with lib_room.m_*)."""
    sc = bpy.context.scene
    lst = list(sc.get(APPROVED_KEY, []))
    entry = '%s | %s' % (code, reason)
    if entry not in lst:
        lst.append(entry)
    sc[APPROVED_KEY] = lst


# ------------------------------------------------------------------ instances and copies
def inst(src, name, coll, M=None, offset=None):
    """Linked duplicate of an existing object (shares mesh/light data). M: world matrix applied on top."""
    o = bpy.data.objects[src] if isinstance(src, str) else src
    n = o.copy()
    n.name = name
    coll.objects.link(n)
    if M is not None:
        n.matrix_world = M @ o.matrix_world
    elif offset is not None:
        n.location = o.location + Vector(offset)
    return n


def group(pairs, coll, M):
    """Instance several objects with one transform: pairs = [(source_name, new_name), ...]."""
    return [inst(s, t, coll, M=M) for s, t in pairs]


def merge(name, parts, coll):
    """Bake the modifiers of several new parts into one mesh (keeps material slots), so it can be instanced."""
    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    bm, mats = bmesh.new(), []
    for p in parts:
        me = bpy.data.meshes.new_from_object(p.evaluated_get(dg))
        me.transform(p.matrix_world)
        remap = []
        for m in me.materials:
            if m not in mats:
                mats.append(m)
            remap.append(mats.index(m))
        idx = [0] * len(me.polygons)
        me.polygons.foreach_get('material_index', idx)
        me.polygons.foreach_set('material_index', [remap[i] for i in idx])
        bm.from_mesh(me)
        bpy.data.meshes.remove(me)
    for p in parts:
        d = p.data
        bpy.data.objects.remove(p, do_unlink=True)
        if d is not None and d.users == 0:
            bpy.data.meshes.remove(d)
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    for m in mats:
        me.materials.append(m)
    ob = bpy.data.objects.new(name, me)
    coll.objects.link(ob)
    return ob


# ------------------------------------------------------------------ architecture
def wall(name, x0, x1, y0, y1, z0, z1, material, coll, bevel=0):
    """Axis-aligned box in metres (x0..x1, y0..y1, z0..z1) with real-world UVs."""
    return box(name, (x0, x1, y0, y1, z0, z1), material, coll, bevel=bevel)


# ------------------------------------------------------------------ cameras
def camera(name, loc, yaw_deg, lens=None, coll=None, shift=(0.0, 0.0), clip_start=0.1, exposure=None, white_balance=None):
    """Level perspective camera (two-point: pitch 90, roll 0). yaw_deg is the view direction (0 = +X, 90 = +Y).
    loc = (x, y) puts it at the room's eye height; lens defaults to the room's lens (style.json).
    Frame verticals with shift, never with tilt. exposure / white_balance default to the room's look and are
    stored on the object; change them for a space only when it needs it and the user approved the preview."""
    lens = lens or _style('lens_mm', what='lens')
    if len(loc) == 2:
        loc = (loc[0], loc[1], _style('eye_height_m', what='eye height'))
    exposure = exposure if exposure is not None else STYLE.get('exposure')
    white_balance = white_balance if white_balance is not None else STYLE.get('white_balance')
    cd = bpy.data.cameras.new(name)
    cd.sensor_width, cd.sensor_fit = STYLE.get('sensor_mm') or 36.0, 'HORIZONTAL'
    cd.lens = lens
    cd.shift_x, cd.shift_y = shift
    cd.clip_start, cd.clip_end = clip_start, 400.0
    ob = bpy.data.objects.new(name, cd)
    ob.location = loc
    ob.rotation_euler = (radians(90), 0.0, radians(yaw_deg - 90))
    (coll or bpy.context.scene.collection).objects.link(ob)
    if exposure is not None:
        ob['exposure'] = float(exposure)
    if white_balance is not None:
        ob['white_balance'] = float(white_balance)
    return ob


def plan_camera(name, x0, x1, y0, y1, cut_z=None, coll=None, margin=0.6, height=None):
    """Top orthographic plan of a footprint, cut like a section plan: clip_start removes everything above cut_z.
    cut_z defaults to the original room's plan cut, else 0.35 m under its ceiling."""
    if cut_z is None:
        cut_z = STYLE.get('plan_cut_z') or (_style('ceiling_height_m', what='ceiling height') - 0.35)
    height = height or cut_z + 6.0
    cd = bpy.data.cameras.new(name)
    cd.type = 'ORTHO'
    cd.ortho_scale = max(x1 - x0, y1 - y0) + 2 * margin
    cd.clip_start, cd.clip_end = height - cut_z, height + 1.0
    ob = bpy.data.objects.new(name, cd)
    ob.location = ((x0 + x1) / 2, (y0 + y1) / 2, height)
    ob.rotation_euler = (0.0, 0.0, 0.0)
    (coll or bpy.context.scene.collection).objects.link(ob)
    return ob


def elevation_camera(name, centre, yaw_deg, width, cut_distance, coll=None, z=None):
    """Orthographic elevation; clip_start = distance to the section cut so the near wall reads as a cut.
    z defaults to the room's elevation cameras, else half its ceiling height."""
    z = z if z is not None else (STYLE.get('elevation_z') or _style('ceiling_height_m', what='ceiling height') / 2)
    cd = bpy.data.cameras.new(name)
    cd.type, cd.ortho_scale = 'ORTHO', width
    cd.clip_start, cd.clip_end = cut_distance, cut_distance + 30
    ob = bpy.data.objects.new(name, cd)
    ob.location = (centre[0], centre[1], z)
    ob.rotation_euler = (radians(90), 0.0, radians(yaw_deg - 90))
    (coll or bpy.context.scene.collection).objects.link(ob)
    return ob


def light(name, ltype, loc, coll, power, temp=None, **kw):
    """lib_room.light with the room's main light temperature as the default (style 'light_kelvin_main')."""
    return _light(name, ltype, loc, coll, power, temp=temp if temp is not None else STYLE.get('light_kelvin_main'), **kw)
