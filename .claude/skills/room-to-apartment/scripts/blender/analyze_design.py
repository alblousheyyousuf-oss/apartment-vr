"""Read the design language out of a .blend file itself (phase 1 of room-to-apartment).

Writes <out_dir>/design_language.json (everything) and <out_dir>/design_language.md (the summary to
turn into the analysis message). Nothing in the file is changed or saved.

    python3 analyze_design.py <file.blend> <out_dir>                     (bpy installed as a module)
    blender -b <file.blend> --python analyze_design.py -- <out_dir>      (any Blender 3.x - 5.x)

Reports: materials with their codes (name, base colour hex, roughness, metal, transmission, emission,
image/procedural sources), lights and emissive materials with colour temperature, colour management,
world, cameras, recurring dimensions, repeated-element spacing (slat pitch etc.), instances,
collections, naming prefixes and decor density.
"""
import json
import math
import os
import re
import sys
from collections import Counter, defaultdict

import bpy

argv = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else sys.argv[1:]
if argv and argv[0].endswith('.blend'):
    bpy.ops.wm.open_mainfile(filepath=os.path.abspath(argv[0]))
    argv = argv[1:]
OUT = os.path.abspath(argv[0] if argv else os.path.dirname(bpy.data.filepath) or '.')
os.makedirs(OUT, exist_ok=True)

EXTERIOR = re.compile(r'(exterior|backplate|sky|ground_haze|environment|hdri)', re.I)
DECOR = {'plant': r'plant|leaf|foliage|tree|branch|blossom|flower', 'vase/bowl/tray': r'vase|bowl|tray|jar|pot\b|ceramic',
         'books': r'book', 'cushions/pillows': r'cushion|pillow', 'throws/runners': r'throw|runner|blanket',
         'lamps': r'lamp|pendant|sconce', 'art/frames': r'art|frame|canvas|print|poster', 'rugs': r'rug|carpet',
         'curtains': r'curtain|drape|sheer|blackout', 'small objects': r'candle|clock|sculpt|object|deco'}


def hexc(rgb):                                  # linear RGB -> sRGB hex
    def s(c):
        c = max(0.0, min(1.0, c))
        return 12.92 * c if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055
    return '#%02X%02X%02X' % tuple(int(round(s(c) * 255)) for c in rgb[:3])


def cct(rgb):                                   # approximate colour temperature of a linear Rec.709 colour (McCamy)
    r, g, b = rgb[:3]
    X = 0.4124 * r + 0.3576 * g + 0.1805 * b
    Y = 0.2126 * r + 0.7152 * g + 0.0722 * b
    Z = 0.0193 * r + 0.1192 * g + 0.9505 * b
    s = X + Y + Z
    if s <= 1e-9:
        return None
    x, y = X / s, Y / s
    if abs(0.1858 - y) < 1e-9:
        return None
    n = (x - 0.3320) / (0.1858 - y)
    t = 449 * n ** 3 + 3525 * n ** 2 + 6823.3 * n + 5520.33
    return int(round(t / 50.0) * 50) if 1000 < t < 25000 else None


def r3(v, k=3):
    return [round(float(x), k) for x in v]


def socket(node, *names):
    for n in names:
        if n in node.inputs:
            return node.inputs[n]
    return None


def trace_colour(sock, depth=0):
    """Describe what drives a colour socket: constant, RGB node, colour ramp stops, image, or a procedure."""
    if sock is None:
        return None
    if not sock.is_linked:
        v = sock.default_value
        try:
            return {'kind': 'constant', 'hex': hexc(v), 'linear': r3(v)}
        except TypeError:
            return {'kind': 'constant', 'value': round(float(v), 3)}
    node = sock.links[0].from_node
    t = node.bl_idname
    if t == 'ShaderNodeRGB':
        return {'kind': 'rgb', 'hex': hexc(node.outputs[0].default_value)}
    if t == 'ShaderNodeValToRGB':
        return {'kind': 'ramp', 'stops': [{'pos': round(e.position, 3), 'hex': hexc(e.color)} for e in node.color_ramp.elements]}
    if t == 'ShaderNodeTexImage' and node.image:
        im = node.image
        d = {'kind': 'image', 'image': im.name, 'size': list(im.size), 'colorspace': im.colorspace_settings.name}
        try:
            if im.size[0] * im.size[1] <= 4096 * 4096:
                px = im.pixels[:]
                step = max(1, len(px) // 4 // 20000) * 4
                n = len(px[::step])
                if n:
                    avg = [sum(px[i::step]) / max(1, len(px[i::step])) for i in range(3)]
                    d['mean_hex'] = hexc(avg)
        except Exception:
            pass
        return d
    if t == 'ShaderNodeBlackbody':
        return {'kind': 'blackbody', 'kelvin': round(node.inputs['Temperature'].default_value)}
    if depth < 3 and t in ('ShaderNodeMix', 'ShaderNodeMixRGB'):
        ins = [i for i in node.inputs if i.type == 'RGBA']
        return {'kind': 'mix', 'of': [trace_colour(i, depth + 1) for i in ins[:2]]}
    if depth < 3 and t in ('ShaderNodeHueSaturation', 'ShaderNodeBrightContrast', 'ShaderNodeGamma', 'ShaderNodeInvert'):
        return {'kind': t.replace('ShaderNode', '').lower(), 'of': trace_colour(socket(node, 'Color'), depth + 1)}
    return {'kind': 'procedural', 'node': t.replace('ShaderNode', '')}


def trace_value(sock):
    if sock is None:
        return None
    if not sock.is_linked:
        return round(float(sock.default_value), 3)
    n = sock.links[0].from_node
    if n.bl_idname == 'ShaderNodeValue':
        return round(float(n.outputs[0].default_value), 3)
    if n.bl_idname == 'ShaderNodeMapRange':
        return 'map %s..%s' % (round(n.inputs['To Min'].default_value, 3), round(n.inputs['To Max'].default_value, 3))
    return 'driven by ' + n.bl_idname.replace('ShaderNode', '')


def material_info(m):
    d = {'name': m.name, 'users': m.users, 'objects': []}
    if not m.node_tree:
        d['base'] = {'kind': 'constant', 'hex': hexc(m.diffuse_color)}
        return d
    nt = m.node_tree
    types = Counter(n.bl_idname.replace('ShaderNode', '') for n in nt.nodes)
    d['node_types'] = dict(types.most_common(12))
    d['images'] = sorted({n.image.name for n in nt.nodes if n.bl_idname == 'ShaderNodeTexImage' and n.image})
    p = next((n for n in nt.nodes if n.bl_idname == 'ShaderNodeBsdfPrincipled'), None)
    if p:
        d['base'] = trace_colour(socket(p, 'Base Color'))
        d['roughness'] = trace_value(socket(p, 'Roughness'))
        d['metallic'] = trace_value(socket(p, 'Metallic'))
        d['transmission'] = trace_value(socket(p, 'Transmission Weight', 'Transmission'))
        d['alpha'] = trace_value(socket(p, 'Alpha'))
        d['coat'] = trace_value(socket(p, 'Coat Weight', 'Clearcoat'))
        d['sheen'] = trace_value(socket(p, 'Sheen Weight', 'Sheen'))
        es = socket(p, 'Emission Strength')
        ec = socket(p, 'Emission Color', 'Emission')
        if es is not None and (es.is_linked or es.default_value > 0) and ec is not None:
            d['emission'] = {'strength': trace_value(es), 'colour': trace_colour(ec)}
        d['bump'] = socket(p, 'Normal') is not None and socket(p, 'Normal').is_linked
    for n in nt.nodes:
        if n.bl_idname == 'ShaderNodeEmission':
            d['emission'] = {'strength': trace_value(n.inputs['Strength']), 'colour': trace_colour(n.inputs['Color'])}
        if n.bl_idname == 'ShaderNodeBsdfGlass':
            d['glass'] = True
    if 'emission' in d:
        c = d['emission']['colour'] or {}
        if c.get('kind') == 'blackbody':
            d['emission']['kelvin'] = c['kelvin']
        elif 'linear' in c:
            d['emission']['kelvin_est'] = cct(c['linear'])
    return d


def classify(name, info):
    n = name.lower()
    for k, pat in [('wood', r'wood|walnut|oak|ash|veneer|timber|slat'), ('stone', r'stone|marble|granite|quartz|terrazzo|porcelain|tile|ceramic'),
                   ('fabric', r'fabric|boucle|linen|velvet|suede|felt|wool|knit|cotton|curtain|rug|textile|leather'),
                   ('metal', r'metal|alu|steel|brass|chrome|iron|black_anod|gold'), ('glass', r'glass|mirror'),
                   ('paint/plaster', r'paint|plaster|gypsum|ceiling|wall'), ('lacquer', r'lacquer|laquer|gloss|satin'),
                   ('light', r'led|emiss|light|lamp|screen|diffuser'), ('plant', r'leaf|plant|foliage|blossom')]:
        if re.search(pat, n):
            return k
    if info.get('emission'):
        return 'light'
    if info.get('glass') or (isinstance(info.get('transmission'), float) and info['transmission'] > 0.5):
        return 'glass'
    if isinstance(info.get('metallic'), float) and info['metallic'] > 0.5:
        return 'metal'
    return 'other'


# ------------------------------------------------------------------ gather
sc = bpy.context.scene
objs = [o for o in sc.objects if not EXTERIOR.search(o.name)]
meshes = [o for o in objs if o.type == 'MESH']
mats = {}
for o in objs:
    for s in getattr(o, 'material_slots', []):
        if s.material:
            mats.setdefault(s.material.name, set()).add(o.name)
mat_rows = []
for name in sorted(mats):
    m = bpy.data.materials[name]
    info = material_info(m)
    info['objects'] = sorted(mats[name])[:6]
    info['object_count'] = len(mats[name])
    info['family'] = classify(name, info)
    mat_rows.append(info)
unused = sorted(m.name for m in bpy.data.materials if m.name not in mats and m.users > 0)

lights = []
for o in objs:
    if o.type != 'LIGHT':
        continue
    L = o.data
    k = None
    if getattr(L, 'use_temperature', False):
        k = round(L.temperature)
    elif getattr(L, "node_tree", None):
        bb = next((n for n in L.node_tree.nodes if n.bl_idname == 'ShaderNodeBlackbody'), None)
        if bb:
            k = round(bb.inputs['Temperature'].default_value)
    row = {'name': o.name, 'type': L.type, 'power_W': round(L.energy, 2), 'colour': hexc(L.color),
           'kelvin': k or cct(L.color), 'kelvin_source': 'set' if k else 'estimated from colour',
           'location': r3(o.matrix_world.translation, 2), 'collection': o.users_collection[0].name if o.users_collection else ''}
    if L.type == 'SPOT':
        row['spot_deg'] = round(math.degrees(L.spot_size), 1)
        row['blend'] = round(L.spot_blend, 2)
    if L.type == 'AREA':
        row['size'] = [round(L.size, 3), round(getattr(L, 'size_y', L.size), 3)]
        row['shape'] = L.shape
    if L.type in ('POINT', 'SPOT'):
        row['radius'] = round(getattr(L, 'shadow_soft_size', 0), 3)
    lights.append(row)
light_groups = Counter((l['type'], l['kelvin']) for l in lights)
emissive = [{'material': m['name'], 'objects': m['object_count'], **m['emission']} for m in mat_rows if m.get('emission')]

vs = sc.view_settings
colour = {'display': sc.display_settings.display_device, 'view_transform': vs.view_transform, 'look': vs.look,
          'exposure': round(vs.exposure, 3), 'gamma': round(vs.gamma, 3)}
if hasattr(vs, 'use_white_balance'):
    colour['white_balance'] = {'on': vs.use_white_balance, 'kelvin': round(getattr(vs, 'white_balance_temperature', 0)),
                               'tint': round(getattr(vs, 'white_balance_tint', 0), 2)}
render = {'engine': sc.render.engine, 'resolution': [sc.render.resolution_x, sc.render.resolution_y],
          'fps': sc.render.fps, 'unit_scale': sc.unit_settings.scale_length, 'unit_system': sc.unit_settings.system}
if sc.render.engine == 'CYCLES':
    render['cycles'] = {'samples': sc.cycles.samples, 'denoise': sc.cycles.use_denoising,
                        'max_bounces': sc.cycles.max_bounces, 'clamp_indirect': sc.cycles.sample_clamp_indirect}

world = {}
if sc.world and sc.world.node_tree:
    for n in sc.world.node_tree.nodes:
        if n.bl_idname == 'ShaderNodeBackground':
            world['background'] = trace_colour(n.inputs['Color'])
            world['strength'] = trace_value(n.inputs['Strength'])
        if n.bl_idname == 'ShaderNodeTexEnvironment' and n.image:
            world['hdri'] = n.image.name
        if n.bl_idname == 'ShaderNodeTexSky':
            world['sky'] = n.sky_type

cams = []
for o in objs:
    if o.type != 'CAMERA':
        continue
    c = o.data
    e = o.matrix_world.to_euler('XYZ')
    cams.append({'name': o.name, 'type': c.type, 'lens_mm': round(c.lens, 1), 'sensor_mm': round(c.sensor_width, 1),
                 'ortho_scale': round(c.ortho_scale, 2) if c.type == 'ORTHO' else None,
                 'shift': [round(c.shift_x, 3), round(c.shift_y, 3)], 'clip': [round(c.clip_start, 3), round(c.clip_end, 1)],
                 'location': r3(o.matrix_world.translation, 2), 'rotation_deg': [round(math.degrees(a), 1) for a in e],
                 'dof': {'on': c.dof.use_dof, 'f_stop': round(c.dof.aperture_fstop, 1),
                         'focus_object': c.dof.focus_object.name if c.dof.focus_object else None},
                 'props': {k: (round(o[k], 3) if isinstance(o[k], float) else o[k]) for k in o.keys()
                           if isinstance(o[k], (int, float, str))}})

# dimensions: world-space bounding boxes, rounded to the centimetre
def wbbox(o):
    pts = [o.matrix_world @ __import__('mathutils').Vector(c) for c in o.bound_box]
    lo = [min(p[i] for p in pts) for i in range(3)]
    hi = [max(p[i] for p in pts) for i in range(3)]
    return lo, hi


dims = Counter()
dim_examples = defaultdict(list)
lo_all, hi_all = [1e9] * 3, [-1e9] * 3
bbox = {}
for o in meshes:
    lo, hi = wbbox(o)
    bbox[o.name] = (lo, hi)
    for i in range(3):
        lo_all[i], hi_all[i] = min(lo_all[i], lo[i]), max(hi_all[i], hi[i])
    for i, ax in enumerate('xyz'):
        v = round(hi[i] - lo[i], 2)
        if v >= 0.02:
            dims[v] += 1
            if len(dim_examples[v]) < 4:
                dim_examples[v].append(o.name)
recurring = [{'metres': v, 'count': n, 'examples': dim_examples[v]} for v, n in dims.most_common(25)]
z_tops = Counter(round(bbox[o][1][2], 2) for o in bbox)
ceiling_guess = [{'z': z, 'objects': n} for z, n in z_tops.most_common(6) if z > 2.0]

# repeated elements: same mesh data (instances) or the same name stem -> spacing along their main axis
groups = defaultdict(list)
for o in meshes:
    groups[('data', o.data.name)].append(o)
    stem = re.sub(r'([._]\d+)+$', '', o.name)
    if stem != o.name:
        groups[('stem', stem)].append(o)
repeats = []
seen = set()
for (kind, key), arr in groups.items():
    if len(arr) < 4 or (kind == 'stem' and frozenset(o.name for o in arr) in seen):
        continue
    seen.add(frozenset(o.name for o in arr))
    P = [o.matrix_world.translation for o in arr]
    spread = [max(p[i] for p in P) - min(p[i] for p in P) for i in range(3)]
    ax = spread.index(max(spread))
    xs = sorted(p[ax] for p in P)
    steps = Counter(round(b - a, 3) for a, b in zip(xs, xs[1:]) if b - a > 1e-4)
    if not steps:
        continue
    pitch, cnt = steps.most_common(1)[0]
    lo, hi = bbox[arr[0].name]
    repeats.append({'what': key, 'by': 'shared mesh (instances)' if kind == 'data' else 'name', 'count': len(arr),
                    'axis': 'xyz'[ax], 'pitch_m': pitch, 'pitch_share': round(cnt / max(1, len(xs) - 1), 2),
                    'element_size_m': r3([hi[i] - lo[i] for i in range(3)], 3)})
repeats.sort(key=lambda r: -r['count'])

shared = sorted(((d.name, d.users) for d in bpy.data.meshes if d.users > 1), key=lambda t: -t[1])[:20]

colls = []
for c in bpy.data.collections:
    ob = [o for o in c.objects if o.name in sc.objects]
    if not ob:
        continue
    colls.append({'name': c.name, 'objects': len(ob), 'meshes': sum(o.type == 'MESH' for o in ob),
                  'lights': sum(o.type == 'LIGHT' for o in ob), 'cameras': sum(o.type == 'CAMERA' for o in ob),
                  'faces': sum(len(o.data.polygons) for o in ob if o.type == 'MESH')})

prefixes = Counter(re.match(r'^([A-Za-z]+_)', n).group(1) for n in [o.name for o in objs] + list(mats)
                   if re.match(r'^([A-Za-z]+_)', n))
footprint = max(0.01, (hi_all[0] - lo_all[0]) * (hi_all[1] - lo_all[1]))
decor = {k: sum(1 for o in meshes if re.search(p, o.name, re.I)) for k, p in DECOR.items()}
density = {'mesh_objects': len(meshes), 'footprint_m2': round(footprint, 1),
           'objects_per_m2': round(len(meshes) / footprint, 2), 'decor_counts': decor,
           'decor_per_m2': round(sum(decor.values()) / footprint, 2)}
density['level'] = ('rich' if density['decor_per_m2'] > 1.2 else 'curated' if density['decor_per_m2'] > 0.4 else 'minimal')

# ------------------------------------------------------------------ house style: the values new spaces inherit
def _mode(vals, nd=1):
    vals = [round(v, nd) for v in vals if v is not None]
    return Counter(vals).most_common(1)[0][0] if vals else None


def _median(vals):
    vals = sorted(v for v in vals if v is not None)
    return vals[len(vals) // 2] if vals else None


persp = [c for c in cams if c['type'] == 'PERSP' and not c['name'].startswith(('ANIM_', 'ref'))]
ortho = [c for c in cams if c['type'] == 'ORTHO']
plan_cuts = []
for o in objs:
    if o.type == 'CAMERA' and o.data.type == 'ORTHO' and o.name.upper().startswith('PLAN'):
        if abs(o.matrix_world.to_3x3().col[2].z) > 0.99 and o.data.clip_start > 0.01:
            plan_cuts.append(round(o.matrix_world.translation.z - o.data.clip_start, 2))
elev_z = [c['location'][2] for c in ortho if c['name'].upper().startswith('ELEV')]
num = [int(m.group(1)) for c in colls for m in [re.match(r'^(\d+)_', c['name'])] if m]
ceil_bottoms = [round(bbox[o][0][2], 2) for o in bbox if re.search(r'ceiling', o, re.I) and bbox[o][0][2] > 1.8]
wall_tops = [round(bbox[o][1][2], 2) for o in bbox if re.search(r'^wall|_wall', o, re.I)]
FURN = r'wardrobe|cabinet|closet|cupboard|drawer|shower|oven|fridge|vanity|console|kitchen'
doors = [bbox[o] for o in bbox if re.search(r'door', o, re.I) and re.search(r'leaf', o, re.I) and not re.search(FURN, o, re.I)] or \
        [bbox[o] for o in bbox if re.search(r'door', o, re.I) and not re.search(FURN + r'|frame|lever|handle', o, re.I)]
door_wh = None
if doors:
    w = _median([max(hi[0] - lo[0], hi[1] - lo[1]) for lo, hi in doors])
    h = _median([hi[2] - lo[2] for lo, hi in doors])
    door_wh = [round(w, 2), round(h, 2)]
main = sorted(persp, key=lambda c: c['name'])[0] if persp else None      # the room's first still camera
style = {
    'lens_mm': _mode([c['lens_mm'] for c in persp], 1),
    'eye_height_m': round(_median([c['location'][2] for c in persp]), 2) if persp else None,
    'sensor_mm': _mode([c['sensor_mm'] for c in persp], 1),
    'two_point': all(abs(c['rotation_deg'][0] - 90) < 1.0 and abs(c['rotation_deg'][1]) < 1.0 for c in persp) if persp else None,
    'uses_shift': any(abs(c['shift'][0]) > 1e-4 or abs(c['shift'][1]) > 1e-4 for c in persp),
    'view_transform': colour['view_transform'], 'look': colour['look'],
    'exposure': (main or {}).get('props', {}).get('exposure', colour['exposure']),
    'white_balance': (main or {}).get('props', {}).get('white_balance',
                                                         colour.get('white_balance', {}).get('kelvin') if colour.get('white_balance', {}).get('on') else None),
    'white_balance_tint': colour.get('white_balance', {}).get('tint'),
    'camera_looks': {c['name']: {k: c['props'][k] for k in ('exposure', 'white_balance') if k in c['props']}
                     for c in cams if any(k in c['props'] for k in ('exposure', 'white_balance'))},
    'plan_cut_z': _mode(plan_cuts, 2),
    'elevation_z': round(_median(elev_z), 2) if elev_z else None,
    'ceiling_height_m': _mode(ceil_bottoms, 2) or _mode(wall_tops, 2) or (ceiling_guess[0]['z'] if ceiling_guess else None),
    'door_w_h_m': door_wh,
    'light_kelvin_main': (Counter(l['kelvin'] for l in lights if l['kelvin'] and l['type'] != 'SUN').most_common(1) or [[None]])[0][0],
    'collections_numbered': bool(num), 'collection_next_number': (max(num) + 1) if num else None,
    'collection_number_width': (len(re.match(r'^(\d+)_', next(c['name'] for c in colls if re.match(r'^\d+_', c['name']))).group(1))
                                if num else None),
    'camera_prefixes': sorted({re.match(r'^([A-Z]+_)', c['name']).group(1) for c in cams if re.match(r'^([A-Z]+_)', c['name'])}),
}
json.dump(style, open(os.path.join(OUT, 'style.json'), 'w'), indent=1, ensure_ascii=False)

R = {'file': bpy.data.filepath, 'saved_with_blender': '.'.join(map(str, bpy.data.version)),
     'analysed_with_blender': bpy.app.version_string, 'scene': sc.name, 'render': render, 'colour_management': colour,
     'world': world, 'bounds_m': {'min': r3(lo_all, 2), 'max': r3(hi_all, 2), 'size': r3([hi_all[i] - lo_all[i] for i in range(3)], 2)},
     'ceiling_candidates': ceiling_guess, 'materials': mat_rows, 'materials_unused_in_scene': unused,
     'lights': lights, 'light_groups': [{'type': t, 'kelvin': k, 'count': n} for (t, k), n in light_groups.most_common()],
     'emissive_materials': emissive, 'cameras': cams, 'recurring_dimensions': recurring, 'repeated_elements': repeats[:20],
     'shared_meshes': [{'mesh': n, 'users': u} for n, u in shared], 'collections': colls,
     'name_prefixes': dict(prefixes.most_common(15)), 'decor_density': density, 'style': style}
json.dump(R, open(os.path.join(OUT, 'design_language.json'), 'w'), indent=1, ensure_ascii=False)

# ------------------------------------------------------------------ markdown summary
def fmt_base(b):
    if not b:
        return '-'
    k = b.get('kind')
    if k in ('constant', 'rgb'):
        return b.get('hex', str(b.get('value')))
    if k == 'ramp':
        return 'ramp ' + ' > '.join(s['hex'] for s in b['stops'][:4])
    if k == 'image':
        return 'image %s%s' % (b['image'], (' ~' + b['mean_hex']) if b.get('mean_hex') else '')
    if k == 'mix':
        return 'mix(' + ', '.join(fmt_base(x) for x in b['of'] if x) + ')'
    if k == 'blackbody':
        return '%d K' % b['kelvin']
    return k + (' ' + b.get('node', '') if b.get('node') else '')


L_ = ['# Design language: %s' % os.path.basename(bpy.data.filepath),
      '', 'Saved with Blender %s, scene "%s", %s, colour %s / %s, exposure %s%s.' % (
          R['saved_with_blender'], sc.name, render['engine'], colour['view_transform'], colour['look'], colour['exposure'],
          (', white balance %s K' % colour['white_balance']['kelvin']) if colour.get('white_balance', {}).get('on') else ''),
      'Bounds %s m; ceiling candidates (top z): %s.' % (' x '.join(map(str, R['bounds_m']['size'])),
                                                       ', '.join('%s m (%d)' % (c['z'], c['objects']) for c in ceiling_guess) or '-'),
      '', '## Materials (%d in use)' % len(mat_rows), '', '| code | family | base colour | rough | metal | other | objects |', '|---|---|---|---|---|---|---|']
for m in sorted(mat_rows, key=lambda m: (m['family'], m['name'])):
    other = []
    if m.get('emission'):
        e = m['emission']
        other.append('emits %s%s' % (e.get('strength'), (' @%sK' % (e.get('kelvin') or e.get('kelvin_est'))) if (e.get('kelvin') or e.get('kelvin_est')) else ''))
    if m.get('glass'):
        other.append('glass')
    for k in ('transmission', 'alpha', 'coat', 'sheen'):
        v = m.get(k)
        if isinstance(v, float) and ((k == 'alpha' and v < 1) or (k != 'alpha' and v > 0)):
            other.append('%s %s' % (k, v))
    if m.get('images'):
        other.append('img: ' + ', '.join(m['images'][:2]))
    L_.append('| %s | %s | %s | %s | %s | %s | %d |' % (m['name'], m['family'], fmt_base(m.get('base')), m.get('roughness', '-'),
                                                       m.get('metallic', '-'), '; '.join(other) or '', m['object_count']))
L_ += ['', '## Lighting (%d lights)' % len(lights), '']
L_ += ['- %d x %s at %s K' % (g['count'], g['type'], g['kelvin']) for g in R['light_groups']]
if emissive:
    L_ += ['- emissive: ' + '; '.join('%s x%d (%s K)' % (e['material'], e['objects'], e.get('kelvin') or e.get('kelvin_est') or '?') for e in emissive)]
if world:
    L_ += ['- world: %s' % json.dumps(world, ensure_ascii=False)]
L_ += ['', '## House style (new spaces inherit these; lib_build.use_style reads style.json)', '',
       '- cameras: %s mm lens, eye height %s m, sensor %s mm, two-point %s, shift used %s, prefixes %s' % (
           style['lens_mm'], style['eye_height_m'], style['sensor_mm'], style['two_point'], style['uses_shift'], ', '.join(style['camera_prefixes'])),
       '- look: %s / %s, exposure %s, white balance %s K (tint %s); per camera: %s' % (
           style['view_transform'], style['look'], style['exposure'], style['white_balance'], style['white_balance_tint'],
           json.dumps(style['camera_looks'], ensure_ascii=False) if style['camera_looks'] else 'none'),
       '- ceiling %s m, door %s m, plan cut at %s m, elevations at %s m, main light %s K' % (
           style['ceiling_height_m'], style['door_w_h_m'], style['plan_cut_z'], style['elevation_z'], style['light_kelvin_main']),
       '- collections numbered: %s (next %s)' % (style['collections_numbered'], style['collection_next_number'])]
L_ += ['', '## Recurring dimensions (m, count, examples)', '']
L_ += ['- %s m x%d (%s)' % (r['metres'], r['count'], ', '.join(r['examples'][:3])) for r in recurring[:15]]
L_ += ['', '## Repeated elements', '']
L_ += ['- %s: %d along %s, pitch %s m (%d%% of gaps), element %s' % (r['what'], r['count'], r['axis'], r['pitch_m'],
                                                                     r['pitch_share'] * 100, r['element_size_m']) for r in repeats[:12]]
L_ += ['', '## Cameras', '']
L_ += ['- %s: %s %s mm, shift %s, at %s, rot %s%s' % (c['name'], c['type'], c['lens_mm'], c['shift'], c['location'], c['rotation_deg'],
                                                   (', props ' + json.dumps(c['props'])) if c['props'] else '') for c in cams]
L_ += ['', '## Organisation', '', '- collections: ' + ', '.join('%s (%d)' % (c['name'], c['objects']) for c in colls),
       '- name prefixes: ' + ', '.join('%s %d' % kv for kv in R['name_prefixes'].items()),
       '- shared meshes (instances): ' + (', '.join('%s x%d' % (s['mesh'], s['users']) for s in R['shared_meshes'][:10]) or 'none'),
       '', '## Decor density', '',
       '- %d mesh objects over %s m2 (%s per m2); decor items %s per m2 -> %s' % (
           density['mesh_objects'], density['footprint_m2'], density['objects_per_m2'], density['decor_per_m2'], density['level']),
       '- ' + ', '.join('%s %d' % kv for kv in decor.items() if kv[1])]
if unused:
    L_ += ['', 'Materials in the file but not on any object: ' + ', '.join(unused[:20])]
open(os.path.join(OUT, 'design_language.md'), 'w').write('\n'.join(L_) + '\n')
print('[analyze_design] %d materials, %d lights, %d cameras, %d mesh objects -> %s' % (
    len(mat_rows), len(lights), len(cams), len(meshes), OUT), flush=True)
