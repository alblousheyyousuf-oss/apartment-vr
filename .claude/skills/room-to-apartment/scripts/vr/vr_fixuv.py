"""Collapse lightmap UVs of faces that are not lightmapped, and albedo UVs of faces that are not textured,
to a single point so they never write into (or overlap) the atlases."""
import bpy, json, numpy as np
from vr_config import WORK
bpy.ops.wm.open_mainfile(filepath=WORK + '/vr_prep.blend')
meta = json.load(open(WORK + '/vr_meta.json'))
inv = {i: n for n, i in meta['mat_ids'].items()}
M = meta['materials']
lit_ids = {i for i, n in inv.items() if M[n]['cls'] == 'regular'}
tex_ids = {i for i, n in inv.items() if M[n]['cls'] == 'regular' and M[n]['textured']}
for o in bpy.data.objects:
    if o.type != 'MESH' or o.name.startswith('Exterior'):
        continue
    me = o.data
    nl, nf = len(me.loops), len(me.polygons)
    mid = np.zeros(nf, np.int32); me.attributes['vr_mat'].data.foreach_get('value', mid)
    ls = np.zeros(nf, np.int32); lt = np.zeros(nf, np.int32)
    me.polygons.foreach_get('loop_start', ls); me.polygons.foreach_get('loop_total', lt)
    face_of_loop = np.repeat(np.arange(nf), lt)[np.argsort(np.argsort(np.repeat(ls, lt) + np.concatenate([np.arange(t) for t in lt])))] if False else None
    loop_face = np.empty(nl, np.int32)
    for f in range(nf):
        loop_face[ls[f]:ls[f] + lt[f]] = f
    for layer, keep in (('LM', lit_ids), ('AL', tex_ids)):
        if layer not in me.uv_layers:
            continue
        uv = np.zeros(nl * 2, np.float32); me.uv_layers[layer].uv.foreach_get('vector', uv); uv = uv.reshape(-1, 2)
        bad = ~np.isin(mid[loop_face], list(keep))
        uv[bad] = 0.0
        me.uv_layers[layer].uv.foreach_set('vector', uv.ravel())
    print(o.name if o.name.startswith('VR_') else '.', end=' ', flush=True)
bpy.ops.wm.save_as_mainfile(filepath=WORK + '/vr_prep.blend', compress=False)
print('\nfixed and saved')
