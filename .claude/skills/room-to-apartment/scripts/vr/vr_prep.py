"""VR prep (Blender 5.3): v10 -> walkable, frozen, Quest-budget scene with lightmap + albedo UVs.
    python3 vr_prep.py
Writes vr/work/vr_prep.blend and vr/work/vr_meta.json
"""
import json
import math
import os
import time

import bpy
import bmesh
from bpy_extras.bmesh_utils import bmesh_linked_uv_islands
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree

from vr_config import CFG, WORK, BLEND, scene, EXTERIOR, FLOOR_Z
T0 = time.time()


def log(*a):
    print('[prep %5.1fs]' % (time.time() - T0), *a, flush=True)


bpy.ops.wm.open_mainfile(filepath=BLEND)
for _n in CFG.get('remove_scenes', []):
    if _n in bpy.data.scenes:
        bpy.data.scenes.remove(bpy.data.scenes[_n])
sc = scene(bpy)
vl = sc.view_layers[0]
sc.frame_set(1)

# room zones (Blender x/y): name, x0, x1, y0, y1, exposure (EV), white balance (K) - the values approved per
# space in the still cameras
ZONES = [tuple(z[:7]) for z in CFG['zones']]      # (an 8th value, the zone top, is for the viewer)


def zone_of(x, y):
    best, bd = 0, 1e9
    for i, (_, x0, x1, y0, y1, _, _) in enumerate(ZONES):
        dx = max(x0 - x, 0, x - x1)
        dy = max(y0 - y, 0, y - y1)
        d = dx * dx + dy * dy
        if d < bd:
            best, bd = i, d
    return best


# ------------------------------------------------------------------ doors: open for walking
def world_bbox(o):
    cs = [o.matrix_world @ Vector(c) for c in o.bound_box]
    return Vector([min(c[i] for c in cs) for i in range(3)]), Vector([max(c[i] for c in cs) for i in range(3)])


# design objects that open inside an animation shot (a sliding pane, a door on a hinge empty): take the open pose
POSES = {}
for name, frame in CFG.get('pose_from_frame', []):           # مثال من مشروع الشقة: ["Living_SlidingDoor_Glass_2", 1100]
    sc.frame_set(frame)
    POSES[name] = bpy.data.objects[name].matrix_world.copy()
sc.frame_set(CFG.get('rest_frame', 1))
for o in list(bpy.data.objects) + list(bpy.data.cameras) + [sc]:
    if getattr(o, 'animation_data', None):
        o.animation_data_clear()
for name, M in POSES.items():
    bpy.data.objects[name].matrix_world = M
for name, deg in CFG.get('hinge_rotations', []):             # e.g. ["ANIM_04_HiddenDoor_Hinge", -80]
    h = bpy.data.objects[name]
    h.rotation_euler = (0, 0, math.radians(deg))
    bpy.context.view_layer.update()
    for ch in list(h.children):
        mw = ch.matrix_world.copy()
        ch.parent = None
        ch.matrix_world = mw
bpy.context.view_layer.update()

dg = bpy.context.evaluated_depsgraph_get()


def bvh_world(o, M=None, shrink=1.0):
    ev = o.evaluated_get(dg)
    me = ev.to_mesh()
    M = M or o.matrix_world
    verts = [M @ v.co for v in me.vertices]
    if shrink != 1.0:
        c = sum(verts, Vector()) / len(verts)
        verts = [c + (v - c) * shrink for v in verts]
    polys = [tuple(p.vertices) for p in me.polygons]
    ev.to_mesh_clear()
    return BVHTree.FromPolygons(verts, polys), verts


# hinged doors to open for walking: leaf object + a point (Blender x, y) inside the room it should swing into
HINGED = [(n, tuple(p)) for n, p in CFG.get('hinged_doors', [])]
door_report = []
for leaf_name, room_c in HINGED:
    leaf = bpy.data.objects[leaf_name]
    a, b = world_bbox(leaf)
    thin = 0 if (b.x - a.x) < (b.y - a.y) else 1       # axis of the leaf thickness
    wide = 1 - thin
    levers = []
    for o in sc.objects:
        if 'Lever' in o.name and o.type == 'MESH':
            la, lb = world_bbox(o)
            c = (la + lb) / 2
            if a[wide] - 0.02 <= c[wide] <= b[wide] + 0.02 and a[thin] - 0.09 <= c[thin] <= b[thin] + 0.09 \
                    and 0.8 < c.z < 1.3:
                levers.append(o)
    lc = sum(((world_bbox(o)[0] + world_bbox(o)[1]) / 2 for o in levers), Vector()) / max(1, len(levers))
    hinge_w = b[wide] if abs(lc[wide] - a[wide]) < abs(lc[wide] - b[wide]) else a[wide]
    hinge = Vector((0, 0, 0))
    hinge[wide] = hinge_w
    hinge[thin] = (a[thin] + b[thin]) / 2
    exclude = {leaf.name} | {o.name for o in levers}
    obstacles = []
    for o in sc.objects:
        if o.type != 'MESH' or o.name in exclude or 'Frame' in o.name or o.name.startswith(EXTERIOR):
            continue
        oa, ob_ = world_bbox(o)
        if (ob_.x < hinge.x - 1.0 or oa.x > hinge.x + 1.0 or ob_.y < hinge.y - 1.0 or oa.y > hinge.y + 1.0):
            continue
        obstacles.append(o)
    obs_bvh = [(o.name, bvh_world(o)[0]) for o in obstacles]
    chosen = None
    for ang_deg in (90, 80, 70, 60):
        cands = []
        for sgn in (1, -1):
            ang = math.radians(ang_deg) * sgn
            R = Matrix.Translation(hinge) @ Matrix.Rotation(ang, 4, 'Z') @ Matrix.Translation(-hinge)
            bv, verts = bvh_world(leaf, R @ leaf.matrix_world, shrink=0.97)
            cen = sum(verts, Vector()) / len(verts)
            hits = [n for n, ob in obs_bvh if bv.overlap(ob)]
            dist_room = (Vector((cen.x, cen.y)) - Vector(room_c)).length
            cands.append((len(hits) > 0, dist_room, ang, hits))
        cands.sort(key=lambda t: (t[0], t[1]))
        if not cands[0][0]:
            chosen = cands[0]
            break
    if chosen:
        R = Matrix.Translation(hinge) @ Matrix.Rotation(chosen[2], 4, 'Z') @ Matrix.Translation(-hinge)
        for o in [leaf] + levers:
            o.matrix_world = R @ o.matrix_world
        door_report.append((leaf_name, round(math.degrees(chosen[2])), [o.name for o in levers]))
    else:
        door_report.append((leaf_name, 'kept closed', [c[3] for c in cands]))
log('doors', door_report)
bpy.context.view_layer.update()

# ------------------------------------------------------------------ material classes
SPECIAL = CFG.get('special_materials', {})        # material -> glass | mirror | backplate
OPACITY = CFG.get('opacity', {})                   # see-through materials (sheer curtains, mesh chairs, glass)
PAINT = CFG.get('measure_albedo_prefix', 'M_Paint_')
GLASS = next((k for k, v in SPECIAL.items() if v == 'glass'), None)


def principled(m):
    if not m.node_tree:
        return None
    out = [n for n in m.node_tree.nodes if n.bl_idname == 'ShaderNodeOutputMaterial' and n.is_active_output] or \
          [n for n in m.node_tree.nodes if n.bl_idname == 'ShaderNodeOutputMaterial']
    ps = [n for n in m.node_tree.nodes if n.bl_idname == 'ShaderNodeBsdfPrincipled']
    return ps[0] if ps else None


def is_emissive_only(m):
    if not m.node_tree:
        return False
    outs = [n for n in m.node_tree.nodes if n.bl_idname == 'ShaderNodeOutputMaterial']
    for o in outs:
        s = o.inputs['Surface']
        if s.is_linked and s.links[0].from_node.bl_idname == 'ShaderNodeEmission':
            return True
    return False


def textured(m):
    if m.name.startswith(PAINT):
        return False   # subtle procedural variation only: use the measured average colour
    p = principled(m)
    if p is not None:
        return p.inputs['Base Color'].is_linked
    # other BSDF setups: any linked colour input on a BSDF node
    for n in (m.node_tree.nodes if m.node_tree else []):
        if n.bl_idname.startswith('ShaderNodeBsdf') and 'Color' in n.inputs and n.inputs['Color'].is_linked:
            return True
    return False


MAT = {}
for m in bpy.data.materials:
    p = principled(m)
    d = {'name': m.name, 'cls': SPECIAL.get(m.name, 'emissive' if is_emissive_only(m) else 'regular'),
         'textured': textured(m), 'opacity': OPACITY.get(m.name, 1.0),
         'measure_albedo': bool(m.name.startswith(PAINT) and principled(m) is not None
                                and principled(m).inputs['Base Color'].is_linked)}
    if p is not None:
        bc = list(p.inputs['Base Color'].default_value)[:3]
        met = p.inputs['Metallic'].default_value
        ior = p.inputs['IOR'].default_value
        lvl = p.inputs['Specular IOR Level'].default_value
        f0 = min(0.08, ((ior - 1) / (ior + 1)) ** 2 * 2 * lvl)
        coat = p.inputs['Coat Weight'].default_value
        d.update(base=bc, metallic=met, rough=p.inputs['Roughness'].default_value, f0=f0,
                 coat=coat, coat_rough=p.inputs['Coat Roughness'].default_value,
                 sheen=p.inputs['Sheen Weight'].default_value,
                 transmission=p.inputs['Transmission Weight'].default_value)
    else:
        d.update(base=list(m.diffuse_color)[:3], metallic=0.0, rough=0.5, f0=0.04, coat=0, coat_rough=0.03,
                 sheen=0, transmission=0)
        if m.name == GLASS:
            d.update(base=[0.9, 0.93, 0.95], f0=0.04, rough=0.0)
    MAT[m.name] = d
log('material classes', {k: v['cls'] for k, v in MAT.items() if v['cls'] != 'regular'},
    'textured:', sorted(k for k, v in MAT.items() if v['textured']))

# ------------------------------------------------------------------ geometry: real meshes, single user, budget
keep = [o for o in sc.objects if o.type == 'MESH' and not o.hide_render and o.name not in CFG.get('exclude_objects', [])]
for o in list(sc.objects):
    if o not in keep and o.type == 'MESH':
        bpy.data.objects.remove(o)
for o in sc.objects:
    o.select_set(o in keep)
vl.objects.active = keep[0]
bpy.ops.object.make_single_user(object=True, obdata=True, material=False)
bpy.ops.object.convert(target='MESH')
log('converted', len(keep), 'objects')

TRI_CAP = CFG.get('tri_cap', 14000)         # triangles per object before decimation (headset budget)
dec_report = []
for o in keep:
    tris = sum(len(p.vertices) - 2 for p in o.data.polygons)
    if tris > TRI_CAP and not o.name.startswith(EXTERIOR):
        ratio = max(0.05, TRI_CAP / tris)
        md = o.modifiers.new('VRDecimate', 'DECIMATE')
        md.ratio = ratio
        md.use_collapse_triangulate = False
        with bpy.context.temp_override(object=o, active_object=o, selected_objects=[o]):
            bpy.ops.object.modifier_apply(modifier=md.name)
        dec_report.append((o.name, tris, sum(len(p.vertices) - 2 for p in o.data.polygons)))
log('decimated', len(dec_report), 'objects:', dec_report[:8])

# delete faces nobody can see: below the finished floor, above the ceiling, undersides resting on the floor
# (ceiling_cut_z: highest visible surface, e.g. inside coves; default = the ceiling height + 0.165 m)
CEIL_CUT = CFG.get('ceiling_cut_z') or CFG['zone_height'] + 0.165
removed = 0
for o in keep:
    if o.name.startswith(EXTERIOR):
        continue
    bm = bmesh.new()
    bm.from_mesh(o.data)
    mw = o.matrix_world
    nm = mw.to_3x3().inverted().transposed()
    kill = []
    for f in bm.faces:
        c = mw @ f.calc_center_median()
        n = (nm @ f.normal).normalized()
        if c.z < FLOOR_Z - 0.01 or c.z > CEIL_CUT or (n.z < -0.95 and c.z < FLOOR_Z + 0.03):
            kill.append(f)
    removed += len(kill)
    bmesh.ops.delete(bm, geom=kill, context='FACES')
    bm.to_mesh(o.data)
    bm.free()
log('removed hidden faces', removed)
for o in list(keep):
    if len(o.data.polygons) == 0:
        keep.remove(o)
        bpy.data.objects.remove(o)

total_tris = sum(sum(len(p.vertices) - 2 for p in o.data.polygons) for o in keep)
log('objects', len(keep), 'triangles', total_tris)

# ------------------------------------------------------------------ per-face material id + zone
MAT_IDS = {name: i for i, name in enumerate(sorted(MAT))}
for o in keep:
    me = o.data
    mid = me.attributes.new('vr_mat', 'INT', 'FACE')
    zid = me.attributes.new('vr_zone', 'INT', 'FACE')
    mw = o.matrix_world
    slots = [s.material.name if s.material else None for s in o.material_slots]
    mvals, zvals = [], []
    for p in me.polygons:
        name = slots[p.material_index] if p.material_index < len(slots) else None
        mvals.append(MAT_IDS.get(name, MAT_IDS.get(CFG.get('fallback_material', ''), 0)))
        c = mw @ p.center
        zvals.append(zone_of(c.x, c.y))
    mid.data.foreach_set('value', mvals)
    zid.data.foreach_set('value', zvals)

# ------------------------------------------------------------------ UVs
bake_objs = [o for o in keep if not o.name.startswith(EXTERIOR)]
inv_mat = {i: n for n, i in MAT_IDS.items()}


def face_class(me, poly_index, mvals):
    return MAT[inv_mat[mvals[poly_index]]]


def select_faces(objs, pred):
    for o in objs:
        me = o.data
        mv = [0] * len(me.polygons)
        me.attributes['vr_mat'].data.foreach_get('value', mv)
        sel = [bool(pred(MAT[inv_mat[mv[i]]])) for i in range(len(me.polygons))]
        me.polygons.foreach_set('select', sel)
        me.update()


def edit_multi(objs):
    bpy.ops.object.mode_set(mode='OBJECT')
    for o in sc.objects:
        o.select_set(False)
    for o in objs:
        o.select_set(True)
    vl.objects.active = objs[0]
    bpy.ops.object.mode_set(mode='EDIT')


sc.tool_settings.use_uv_select_sync = True
for o in bake_objs:
    me = o.data
    for name in ('LM', 'AL'):
        if name not in me.uv_layers:
            me.uv_layers.new(name=name)

# lightmap UVs: every face that is lit by baked lighting (not glass / mirror / emissive)
LM_ATLAS = CFG.get('lightmap_size', 2048)
LM_MARGIN = 3.0 / LM_ATLAS
for o in bake_objs:
    o.data.uv_layers.active = o.data.uv_layers['LM']
select_faces(bake_objs, lambda m: m['cls'] in ('regular',))
edit_multi(bake_objs)
bpy.ops.uv.smart_project(angle_limit=math.radians(60), island_margin=0.0, area_weight=0.0, scale_to_bounds=False)
bpy.ops.uv.average_islands_scale()
bpy.ops.object.mode_set(mode='OBJECT')


def faces_area(o, pred):
    me = o.data
    mv = [0] * len(me.polygons)
    me.attributes['vr_mat'].data.foreach_get('value', mv)
    s = o.matrix_world.to_scale()
    k = abs(s.x * s.y * s.z) ** (2 / 3)
    return sum(p.area for i, p in enumerate(me.polygons) if pred(MAT[inv_mat[mv[i]]])) * k


lit = lambda m: m['cls'] == 'regular'
areas = sorted(((o.matrix_world.translation.x + 0.0, faces_area(o, lit), o) for o in bake_objs if faces_area(o, lit) > 0),
               key=lambda t: (world_bbox(t[2])[0].x + world_bbox(t[2])[1].x) / 2)
tot = sum(a for _, a, _ in areas)
groups, acc = [[], []], 0.0
for _, a, o in areas:
    groups[0 if acc < tot / 2 else 1].append(o)
    acc += a
LM_GROUPS = []
for gi, objs in enumerate(groups):
    select_faces(objs, lit)
    edit_multi(objs)
    bpy.ops.uv.pack_islands(udim_source='CLOSEST_UDIM', rotate=True, rotate_method='AXIS_ALIGNED', scale=True,
                            merge_overlap=False, margin_method='FRACTION', margin=LM_MARGIN, shape_method='AABB')
    bpy.ops.object.mode_set(mode='OBJECT')
    ga = sum(faces_area(o, lit) for o in objs)
    # measured density: UV area of lit faces vs 3D area
    uva = 0.0
    for o in objs:
        me = o.data
        uv = me.uv_layers['LM'].uv
        mv = [0] * len(me.polygons)
        me.attributes['vr_mat'].data.foreach_get('value', mv)
        for i, p in enumerate(me.polygons):
            if not lit(MAT[inv_mat[mv[i]]]):
                continue
            pts = [uv[li].vector for li in p.loop_indices]
            s = 0.0
            for k in range(1, len(pts) - 1):
                s += abs((pts[k] - pts[0]).cross(pts[k + 1] - pts[0])) / 2
            uva += s
    dens = math.sqrt(uva * LM_ATLAS * LM_ATLAS / max(ga, 1e-6))
    LM_GROUPS.append({'objects': [o.name for o in objs], 'area_m2': ga, 'uv_fill': uva, 'px_per_m': dens})
    for o in objs:
        o['vr_lm'] = gi
    log('lightmap atlas %d: %d objects, %.0f m2, fill %.0f%%, %.0f px/m' % (gi, len(objs), ga, uva * 100, dens))

# albedo UVs: only faces whose material has real colour detail; weight density by material type
AL_ATLAS = CFG.get('albedo_size', 4096)
AL_MARGIN = 8.0 / AL_ATLAS
tex = lambda m: m['textured'] and m['cls'] == 'regular'
tex_objs = [o for o in bake_objs if faces_area(o, tex) > 0]
for o in bake_objs:
    o.data.uv_layers.active = o.data.uv_layers['AL']
select_faces(tex_objs, tex)
edit_multi(tex_objs)
bpy.ops.uv.smart_project(angle_limit=math.radians(60), island_margin=0.0, area_weight=0.0, scale_to_bounds=False)
bpy.ops.uv.average_islands_scale()
bpy.ops.object.mode_set(mode='OBJECT')


def density_weight(name):
    n = name.lower()
    if 'porcelain' in n or 'floor' in n or 'tile' in n:
        return 1.5
    if 'stone' in n or 'marble' in n or 'terrazzo' in n:
        return 1.35
    if 'wood' in n or 'oak' in n or 'walnut' in n or 'veneer' in n or 'fluted' in n:
        return 1.2
    if 'rug' in n or 'knit' in n or 'linen' in n or 'boucle' in n or 'fabric' in n:
        return 0.8
    return 1.0


for o in tex_objs:
    bm = bmesh.new()
    bm.from_mesh(o.data)
    uvl = bm.loops.layers.uv['AL']
    mat_l = bm.faces.layers.int['vr_mat']
    sel_faces = [f for f in bm.faces if tex(MAT[inv_mat[f[mat_l]]])]
    for isl in bmesh_linked_uv_islands(bm, uvl):
        isl = [f for f in isl if f in set(sel_faces)]
        if not isl:
            continue
        w = density_weight(inv_mat[isl[0][mat_l]])
        if abs(w - 1) < 1e-3:
            continue
        cs = [l[uvl].uv for f in isl for l in f.loops]
        c = sum(cs, Vector((0, 0))) / len(cs)
        for f in isl:
            for l in f.loops:
                l[uvl].uv = c + (l[uvl].uv - c) * w
    bm.to_mesh(o.data)
    bm.free()
select_faces(tex_objs, tex)
edit_multi(tex_objs)
bpy.ops.uv.pack_islands(udim_source='CLOSEST_UDIM', rotate=True, rotate_method='AXIS_ALIGNED', scale=True,
                        merge_overlap=False, margin_method='FRACTION', margin=AL_MARGIN, shape_method='AABB')
bpy.ops.object.mode_set(mode='OBJECT')
ta = sum(faces_area(o, tex) for o in tex_objs)
log('albedo atlas: %d objects, %.0f m2 of textured surface' % (len(tex_objs), ta))

for o in bake_objs:
    o.data.uv_layers.active = o.data.uv_layers['LM']
    for l in o.data.uv_layers:
        l.active_render = l.name not in ('LM', 'AL')
    if not any(l.active_render for l in o.data.uv_layers):
        o.data.uv_layers['LM'].active_render = True

meta = {'zones': [list(z) for z in CFG['zones']], 'materials': MAT, 'mat_ids': MAT_IDS, 'lm_atlas': LM_ATLAS, 'al_atlas': AL_ATLAS,
        'lm_groups': LM_GROUPS, 'doors': door_report, 'triangles': total_tris,
        'tex_objects': [o.name for o in tex_objs]}
json.dump(meta, open(WORK + '/vr_meta.json', 'w'), indent=1, default=str)
bpy.ops.wm.save_as_mainfile(filepath=WORK + '/vr_prep.blend', compress=False)
log('saved', WORK + '/vr_prep.blend')
