"""Check a rebuilt file against the data it came from: counts, world matrices over 12 frames, cameras, exposure.
    python3 verify_rebuild.py <rebuilt.blend> <Project_data.bin>   (or blender -b ... --python verify_rebuild.py -- ...)
"""
import bpy, sys, json, zipfile, collections
blend, data = sys.argv[-2], sys.argv[-1]
bpy.ops.wm.open_mainfile(filepath=blend)
Z = zipfile.ZipFile(data); D = json.loads(Z.read('scene.json')); R = json.loads(Z.read('verify.json'))
C = collections.Counter
print("version", bpy.app.version_string)
print("objects", len(bpy.data.objects), "expected", len(D['objects']), C(o.type for o in bpy.data.objects))
print("meshes", len(bpy.data.meshes), "materials", len(bpy.data.materials), "lights", len(bpy.data.lights), "cams", len(bpy.data.cameras), "probes", len(bpy.data.lightprobes), "collections", len(bpy.data.collections), "actions", len(bpy.data.actions))
print("modifiers", C(m.type for o in bpy.data.objects for m in o.modifiers))
tv = sum(len(m.vertices) for m in bpy.data.meshes); tf = sum(len(m.polygons) for m in bpy.data.meshes)
print("verts/faces", tv, tf, "expected", sum(m['nv'] for m in D['meshes']), sum(m['nf'] for m in D['meshes']))
sc = bpy.context.scene
worst = (0, None, None)
for fi, f in enumerate(R['frames']):
    sc.frame_set(f)
    for name, mats in R['objects'].items():
        o = bpy.data.objects.get(name)
        if o is None: print("MISSING", name); continue
        m = [x for r in o.matrix_world for x in r]
        d = max(abs(a - b) for a, b in zip(m, mats[fi]))
        if d > worst[0]: worst = (d, name, f)
    for name, v in R['cam_shift'].items():
        o = bpy.data.objects[name]; got = [o.data.shift_x, o.data.shift_y, o.data.lens]
        d = max(abs(a - b) for a, b in zip(got, v[fi]))
        if d > 1e-5: print("CAM DIFF", name, f, got, v[fi])
    e = sc.view_settings.exposure
    if abs(e - R['exposure'][sc.name][fi]) > 1e-6: print("EXPOSURE DIFF", f, e)
print("max world-matrix deviation over %d frames: %.2e (%s @ %s)" % (len(R['frames']), *worst))
print("markers", [(m.name, m.frame, m.camera.name if m.camera else None) for m in sc.timeline_markers][:4], len(sc.timeline_markers))
print("view", sc.view_settings.view_transform, sc.view_settings.look, "| compositor", sc.use_nodes, [n.name for n in sc.node_tree.nodes] if sc.node_tree else None)
L = bpy.data.lights[D['lights'][0]['name']]; print("light sample", L.name, [round(x, 4) for x in L.color], round(L.energy, 3))
print("dof", [(c.name, c.dof.focus_object.name if c.dof.focus_object else None) for c in bpy.data.cameras if c.name.startswith('ANIM_0')][:4])
print("texts", [t.name for t in bpy.data.texts], "images", [(i.name, bool(i.packed_file)) for i in bpy.data.images if i.source == 'FILE'])
