"""Merge each lightmap atlas group into one object so every bake is a single Cycles session."""
import bpy, json
from vr_config import WORK, scene
bpy.ops.wm.open_mainfile(filepath=WORK + '/vr_prep.blend')
sc = scene(bpy); vl = sc.view_layers[0]
meta = json.load(open(WORK + '/vr_meta.json'))
tex = set(meta['tex_objects'])
new_groups, new_tex = [], []
for gi, grp in enumerate(meta['lm_groups']):
    objs = [bpy.data.objects[n] for n in grp['objects'] if n in bpy.data.objects]
    has_tex = any(o.name in tex for o in objs)
    for o in sc.objects: o.select_set(False)
    for o in objs: o.select_set(True)
    vl.objects.active = objs[0]
    bpy.ops.object.join()
    j = vl.objects.active
    j.name = j.data.name = 'VR_LM%d' % gi
    j['vr_lm'] = gi
    print('joined', len(objs), '->', j.name, len(j.data.polygons), 'faces', len(j.material_slots), 'materials',
          [l.name for l in j.data.uv_layers])
    grp = dict(grp); grp['objects'] = [j.name]; new_groups.append(grp)
    if has_tex: new_tex.append(j.name)
left = [o.name for o in sc.objects if o.type == 'MESH' and not o.name.startswith(('VR_LM', 'Exterior'))]
print('objects outside atlases (glass, mirrors, emissive only):', len(left), left[:12])
meta['lm_groups'] = new_groups; meta['tex_objects'] = new_tex
json.dump(meta, open(WORK + '/vr_meta.json', 'w'), indent=1, default=str)
bpy.ops.wm.save_as_mainfile(filepath=WORK + '/vr_prep.blend', compress=False)
