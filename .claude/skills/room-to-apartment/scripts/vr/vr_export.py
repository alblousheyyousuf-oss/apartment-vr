"""Export the prepared VR scene (work/vr_prep.blend) to site/<glb> (model.glb by default) + site/scene.json.
Geometry is grouped by (room zone, lightmap atlas, blend) so the headset draws ~40 batches.
Vertex data: POSITION f32, NORMAL i8 (KHR_mesh_quantization), TEXCOORD_0 = albedo atlas u16,
TEXCOORD_1 = lightmap atlas u16, _MAT u8 (material row in scene.json). Blender Z-up -> glTF Y-up.
"""
import json
import os
import math
import struct

import bpy
import numpy as np
from PIL import Image
import io

from vr_config import CFG, WORK, SITE, scene, EXTERIOR, GROUND, FLOOR_Z, GLB
bpy.ops.wm.open_mainfile(filepath=WORK + '/vr_prep.blend')
sc = scene(bpy)
meta = json.load(open(WORK + '/vr_meta.json'))
measure = json.load(open(WORK + '/measure.json'))
ZONES = meta['zones']
MAT_IDS = dict(meta['mat_ids'])
MATS = meta['materials']

# ---------------------------------------------------------------- material table for the shader
rows = [None] * len(MAT_IDS)
for name, i in MAT_IDS.items():
    d = MATS[name]
    cls = d['cls']
    met, tr = d.get('metallic', 0.0), d.get('transmission', 0.0)
    if d.get('measure_albedo') and name in measure:
        base = measure[name]['rgb']
    else:
        base = d['base']
    textured = 1.0 if d['textured'] and cls == 'regular' else 0.0
    alb = [1.0, 1.0, 1.0] if textured else [c * (1 - met) * (1 - tr) for c in base]
    emit = measure[name]['rgb'] if cls == 'emissive' and name in measure else [0, 0, 0]
    f0, rough = d.get('f0', 0.04), d.get('rough', 0.5)
    if d.get('coat', 0) >= 0.3:
        f0, rough = max(f0, 0.04), min(rough, max(d.get('coat_rough', 0.03), 0.02))
    spec = [base[k] * met + f0 * (1 - met) for k in range(3)]
    kind = {'regular': 0, 'emissive': 1, 'mirror': 2, 'glass': 3}.get(cls, 0)
    if cls == 'emissive':
        alb, spec = [0, 0, 0], [0.0, 0.0, 0.0]
    if cls == 'mirror':
        alb, spec, rough = [0, 0, 0], [0.92, 0.92, 0.92], 0.015
    if cls == 'glass':
        alb, spec, rough = [0, 0, 0], [0.04, 0.04, 0.04], 0.0
    rows[i] = {'name': name, 'alb': alb, 'textured': textured, 'emit': emit, 'spec': spec, 'rough': rough,
               'opacity': d.get('opacity', 1.0), 'sheen': d.get('sheen', 0.0), 'kind': kind}
GROUND_ID = len(rows)
rows.append({'name': 'VR_Ground', 'alb': [0, 0, 0], 'textured': 0, 'emit': measure.get('ground', {'rgb': [0, 0, 0]})['rgb'],
             'spec': [0, 0, 0], 'rough': 1, 'opacity': 1, 'sheen': 0, 'kind': 1})
assert len(rows) < 256

# ---------------------------------------------------------------- gather geometry
_bp = next((k for k, v in CFG.get('special_materials', {}).items() if v == 'backplate'), None)
BACKPLATE_MAT = MAT_IDS.get(_bp, -999) if _bp else -999
groups = {}          # key -> list of per-object chunks
nav_tris = []


def to_gltf(v):      # (n,3) blender -> gltf
    return np.stack([v[:, 0], v[:, 2], -v[:, 1]], 1)


for o in sc.objects:
    if o.type != 'MESH':
        continue
    me = o.data
    me.calc_loop_triangles()
    nl, nt = len(me.loops), len(me.loop_triangles)
    if nt == 0:
        continue
    mw = np.array(o.matrix_world)
    nmat = np.array(o.matrix_world.to_3x3().inverted().transposed())
    co = np.zeros(len(me.vertices) * 3, np.float32)
    me.vertices.foreach_get('co', co)
    co = co.reshape(-1, 3) @ mw[:3, :3].T + mw[:3, 3]
    lv = np.zeros(nl, np.int32)
    me.loops.foreach_get('vertex_index', lv)
    cn = np.zeros(nl * 3, np.float32)
    me.corner_normals.foreach_get('vector', cn)
    cn = cn.reshape(-1, 3) @ nmat.T
    cn /= np.maximum(np.linalg.norm(cn, axis=1, keepdims=True), 1e-9)
    if np.linalg.det(mw[:3, :3]) < 0:
        flip = True
    else:
        flip = False

    def uv_of(name):
        if name not in me.uv_layers:
            return np.zeros((nl, 2), np.float32)
        a = np.zeros(nl * 2, np.float32)
        me.uv_layers[name].uv.foreach_get('vector', a)
        return a.reshape(-1, 2)

    tl = np.zeros(nt * 3, np.int32)
    me.loop_triangles.foreach_get('loops', tl)
    tl = tl.reshape(-1, 3)
    if flip:
        tl = tl[:, ::-1]
    tp = np.zeros(nt, np.int32)
    me.loop_triangles.foreach_get('polygon_index', tp)
    pm = np.zeros(len(me.polygons), np.int32)
    pz = np.zeros(len(me.polygons), np.int32)
    me.attributes['vr_mat'].data.foreach_get('value', pm)
    me.attributes['vr_zone'].data.foreach_get('value', pz)
    tmat, tzone = pm[tp], pz[tp]
    if GROUND and o.name == GROUND:
        tmat[:] = GROUND_ID
    lm = int(o.get('vr_lm', 0))
    is_ext = o.name.startswith(EXTERIOR)
    uv0 = uv_of('Float2') if is_ext else uv_of('AL')
    uv1 = uv_of('LM')
    # loop material = material of a triangle using it (all triangles of a polygon share it)
    lmat = np.zeros(nl, np.int32)
    lmat[tl.ravel()] = np.repeat(tmat, 3)
    for t in np.unique(np.stack([tzone, tmat], 1), axis=0):
        z, m = int(t[0]), int(t[1])
        sel = (tzone == z) & (tmat == m)
        if m == BACKPLATE_MAT:
            key = ('backplate', -1, 0)
        elif m == GROUND_ID:
            key = ('ground', -1, 0)
        else:
            blend = 1 if rows[m]['opacity'] < 0.999 else 0
            key = (z, lm, blend)
        groups.setdefault(key, []).append((co[lv], cn, uv0, uv1, lmat, tl[sel]))
    # walkable floor: faces pointing up near floor level (interior + balcony)
    if not is_ext:
        fn = cn[tl[:, 0]]
        tri_c = co[lv[tl]].mean(1)
        up = (fn[:, 2] > 0.9) & (tri_c[:, 2] < FLOOR_Z + 0.09) & (tri_c[:, 2] > FLOOR_Z - 0.2)
        ok = np.array([rows[m]['kind'] == 0 for m in tmat])
        if (up & ok).any():
            nav_tris.append(co[lv[tl[up & ok]]].reshape(-1, 3))

# ---------------------------------------------------------------- build glb
bin_chunks, buffer_views, accessors = [], [], []
offset = 0


def add_view(data, target=None, stride=None):
    global offset
    b = data.tobytes()
    pad = (-len(b)) % 4
    bin_chunks.append(b + b'\0' * pad)
    bv = {'buffer': 0, 'byteOffset': offset, 'byteLength': len(b)}
    if target:
        bv['target'] = target
    if stride:
        bv['byteStride'] = stride
    buffer_views.append(bv)
    offset += len(b) + pad
    return len(buffer_views) - 1


def add_acc(view, ctype, count, typ, normalized=False, mn=None, mx=None, off=0):
    a = {'bufferView': view, 'componentType': ctype, 'count': int(count), 'type': typ, 'byteOffset': off}
    if normalized:
        a['normalized'] = True
    if mn is not None:
        a['min'], a['max'] = [float(x) for x in mn], [float(x) for x in mx]
    accessors.append(a)
    return len(accessors) - 1


meshes, nodes = [], []
stats = {'triangles': 0, 'vertices': 0}
for key, chunks in sorted(groups.items(), key=lambda kv: str(kv[0])):
    P, N, U0, U1, M, I = [], [], [], [], [], []
    base = 0
    for pos, nrm, uv0, uv1, lmat, tri in chunks:
        used = np.unique(tri.ravel())
        # merge corners with identical vertex + normal + uvs + material
        q = np.concatenate([pos[used], np.round(nrm[used] * 127), np.round(uv0[used] * 65535),
                            np.round(uv1[used] * 65535), lmat[used, None]], 1)
        uq, first, inv = np.unique(q, axis=0, return_index=True, return_inverse=True)
        remap = np.full(len(pos), -1, np.int64)
        remap[used] = inv.ravel()
        src = used[first]
        P.append(pos[src]); N.append(nrm[src]); U0.append(uv0[src]); U1.append(uv1[src]); M.append(lmat[src])
        I.append(remap[tri] + base)
        base += len(src)
    P = to_gltf(np.concatenate(P)).astype(np.float32)
    N = to_gltf(np.concatenate(N))
    U0 = np.concatenate(U0); U1 = np.concatenate(U1); M = np.concatenate(M)
    I = np.concatenate(I).astype(np.uint32).ravel()
    nv = len(P)
    stats['triangles'] += len(I) // 3
    stats['vertices'] += nv
    pv = add_view(P, 34962)
    pa = add_acc(pv, 5126, nv, 'VEC3', mn=P.min(0), mx=P.max(0))
    nb = np.zeros((nv, 4), np.int8)
    nb[:, :3] = np.clip(np.round(N * 127), -127, 127)
    nb[:, 3] = 0
    nbytes = nb.view(np.uint8)
    nbytes[:, 3] = np.clip(M, 0, 255).astype(np.uint8)
    nv_view = add_view(nbytes, 34962, stride=4)
    na = add_acc(nv_view, 5120, nv, 'VEC3', normalized=True)
    ma = add_acc(nv_view, 5121, nv, 'SCALAR', off=3)
    attrs = {'POSITION': pa, 'NORMAL': na, '_MAT': ma}
    u0 = np.clip(np.round(np.stack([U0[:, 0], 1 - U0[:, 1]], 1) * 65535), 0, 65535).astype(np.uint16)
    attrs['TEXCOORD_0'] = add_acc(add_view(u0, 34962), 5123, nv, 'VEC2', normalized=True)
    if key[0] not in ('backplate', 'ground'):
        u1 = np.clip(np.round(np.stack([U1[:, 0], 1 - U1[:, 1]], 1) * 65535), 0, 65535).astype(np.uint16)
        attrs['TEXCOORD_1'] = add_acc(add_view(u1, 34962), 5123, nv, 'VEC2', normalized=True)
    if nv < 65536:
        ia = add_acc(add_view(I.astype(np.uint16), 34963), 5123, len(I), 'SCALAR')
    else:
        ia = add_acc(add_view(I, 34963), 5125, len(I), 'SCALAR')
    name = '%s_%s_%s' % ('z%d' % key[0] if isinstance(key[0], int) else key[0], key[1], key[2])
    meshes.append({'name': name, 'primitives': [{'attributes': attrs, 'indices': ia, 'mode': 4}]})
    extras = {'kind': key[0] if isinstance(key[0], str) else 'std',
              'zone': key[0] if isinstance(key[0], int) else -1, 'lm': key[1], 'blend': key[2]}
    nodes.append({'name': name, 'mesh': len(meshes) - 1, 'extras': extras})

# navigation floor
nav = to_gltf(np.concatenate(nav_tris)).astype(np.float32)
nv_ = add_view(nav, 34962)
na_ = add_acc(nv_, 5126, len(nav), 'VEC3', mn=nav.min(0), mx=nav.max(0))
meshes.append({'name': 'nav', 'primitives': [{'attributes': {'POSITION': na_}, 'mode': 4}]})
nodes.append({'name': 'nav', 'mesh': len(meshes) - 1, 'extras': {'kind': 'nav'}})

gltf = {'asset': {'version': '2.0', 'generator': 'room-to-apartment VR exporter'},
        'extensionsUsed': ['KHR_mesh_quantization'], 'extensionsRequired': ['KHR_mesh_quantization'],
        'scene': 0, 'scenes': [{'nodes': list(range(len(nodes)))}], 'nodes': nodes, 'meshes': meshes,
        'accessors': accessors, 'bufferViews': buffer_views, 'buffers': [{'byteLength': offset}]}
js = json.dumps(gltf, separators=(',', ':')).encode()
js += b' ' * ((-len(js)) % 4)
binb = b''.join(bin_chunks)
glb = struct.pack('<III', 0x46546C67, 2, 12 + 8 + len(js) + 8 + len(binb)) + \
      struct.pack('<II', len(js), 0x4E4F534A) + js + struct.pack('<II', len(binb), 0x004E4942) + binb
open(SITE + '/' + GLB, 'wb').write(glb)

# backplate image (sRGB jpeg, file orientation = glTF orientation)
BACKPLATE = None
if _bp and _bp in bpy.data.materials and bpy.data.materials[_bp].node_tree:
    _im = next((n.image for n in bpy.data.materials[_bp].node_tree.nodes if n.bl_idname == 'ShaderNodeTexImage' and n.image), None)
    if _im is not None:
        src = io.BytesIO(bytes(_im.packed_file.data)) if _im.packed_file else bpy.path.abspath(_im.filepath)
        Image.open(src).convert('RGB').save(SITE + '/backplate.jpg', quality=88)
        BACKPLATE = 'backplate.jpg'

# ---------------------------------------------------------------- scene description for the viewer
def g(x, y, z=0.0):
    return [round(x, 4), round(z, 4), round(-y, 4)]


# viewing spots: name, Blender x, y, facing (deg, 0 = +x, 90 = +y)
SPOTS = [tuple(sp) for sp in CFG['spots']]
zones = []
for z in ZONES:
    name, x0, x1, y0, y1, ev, wb = z[:7]
    top = z[7] if len(z) > 7 else CFG['zone_height']
    zones.append({'name': name, 'min': g(x0, y1, 0.0), 'max': g(x1, y0, top),
                  'probe': g((x0 + x1) / 2, (y0 + y1) / 2, CFG['probe_height']), 'exposure': ev, 'wb': wb})
# white balance matrices for the temperatures the zones use, measured in Blender (cached in work/)
_tint = CFG['white_balance_tint']
_cache = WORK + '/wb_matrices.json'
_have = json.load(open(_cache)) if os.path.exists(_cache) else {}
_need = sorted({int(z[6]) for z in ZONES})
_miss = [t for t in _need if '%d|%.2f' % (t, _tint) not in _have]
if _miss:
    import measure_wb
    for k, m in measure_wb.matrices(_miss, _tint).items():
        _have['%s|%.2f' % (k, _tint)] = m
    json.dump(_have, open(_cache, 'w'))
WB = {str(t): _have['%d|%.2f' % (t, _tint)] for t in _need}
lut = json.load(open(SITE + '/lut.json'))
scene = {'title': CFG.get('title', ''), 'glb': GLB, 'backplate': BACKPLATE, 'materials': rows, 'zones': zones, 'wb': WB, 'lut': lut,
         'backplate_strength': CFG.get('backplate_strength', 2.0),
         'spots': [{'name': n, 'pos': g(x, y, 0.0), 'yaw': a} for n, x, y, a in SPOTS], 'start': 0, 'exposure_offset': 0.0,
         'lightmaps': ['lm%d.hdr' % i for i in range(len(meta['lm_groups']))], 'albedo': 'albedo.jpg', 'stats': stats}
json.dump(scene, open(SITE + '/scene.json', 'w'), ensure_ascii=False, indent=1)
print('GLB %.1f MB, %d batches, %d triangles, %d vertices, nav %d tris' % (
    len(glb) / 1e6, len(nodes), stats['triangles'], stats['vertices'], len(nav) // 3))
