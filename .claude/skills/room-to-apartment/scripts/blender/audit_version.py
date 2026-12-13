"""Check a new version against the previous one before showing it to the user (fixed rules of room-to-apartment).

    python3 audit_version.py <previous.blend> <new.blend> --original <v01.blend>
                             [--allow-moved OBJ1,OBJ2] [--json report.json]

Result and exit code:
  PASS (0)  nothing to fix.
  FIX  (1)  problems you fix yourself and re-run (fast mode: fix and carry on without asking):
            an object from an earlier new space moved, re-meshed, re-materialed or lost; naming (M_, CAM_/ELEV_/
            PLAN_/ANIM_/FOCUS_, Space_Element); a new object directly in the scene root.
  STOP (2)  needs the user's approval, in every mode: a material that is not in the design (not recorded with
            lib_build.approve_new_material) or a copy such as M_Wood.001; any change to an object of the
            ORIGINAL room (--original; without it every earlier object counts as original).
--allow-moved lists objects the user already approved to change (e.g. a door that opens in one shot).
Warns about new objects with identical geometry that are not instances (candidates for linked duplicates).
"""
import hashlib
import json
import re
import sys

import bpy

args = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else sys.argv[1:]
PREV, NEW = args[0], args[1]
ALLOW = set(args[args.index('--allow-moved') + 1].split(',')) if '--allow-moved' in args else set()
JSON_OUT = args[args.index('--json') + 1] if '--json' in args else None
ORIGINAL = args[args.index('--original') + 1] if '--original' in args else None
CAM_PREFIX = ('CAM_', 'ELEV_', 'PLAN_', 'ANIM_')
APPROVED_KEY = 'approved_new_materials'


def geo_hash(me):
    h = hashlib.sha1()
    co = [0.0] * (len(me.vertices) * 3)
    me.vertices.foreach_get('co', co)
    h.update(('%d|%d|' % (len(me.vertices), len(me.polygons))).encode())
    h.update(','.join('%.4f' % c for c in co[::max(1, len(co) // 3000)]).encode())
    return h.hexdigest()[:16]


def shape_key(me):                         # geometry fingerprint independent of position, for instance candidates
    co = [0.0] * (len(me.vertices) * 3)
    me.vertices.foreach_get('co', co)
    if not co:
        return None
    xs, ys, zs = co[0::3], co[1::3], co[2::3]
    return (len(me.vertices), len(me.polygons), round(max(xs) - min(xs), 3), round(max(ys) - min(ys), 3), round(max(zs) - min(zs), 3))


def snapshot():
    sc = bpy.context.scene
    objs = {}
    for o in sc.objects:
        d = {'type': o.type, 'data': o.data.name if o.data else None,
             'matrix': [round(v, 4) for row in o.matrix_world for v in row],
             'materials': [s.material.name if s.material else None for s in getattr(o, 'material_slots', [])],
             'modifiers': [m.type for m in o.modifiers], 'parent': o.parent.name if o.parent else None,
             'collections': [c.name for c in o.users_collection]}
        if o.type == 'MESH':
            d['geo'] = geo_hash(o.data)
            d['shape'] = shape_key(o.data)
        objs[o.name] = d
    return {'scene': sc.name, 'objects': objs, 'materials': sorted(m.name for m in bpy.data.materials),
            'approved': list(sc.get(APPROVED_KEY, [])), 'version': bpy.data.version[:]}


ORIG_NAMES = None
if ORIGINAL:
    bpy.ops.wm.open_mainfile(filepath=ORIGINAL)
    ORIG_NAMES = set(bpy.context.scene.objects.keys())
bpy.ops.wm.open_mainfile(filepath=PREV)
A = snapshot()
bpy.ops.wm.open_mainfile(filepath=NEW)
B = snapshot()

errors, warnings, stops = [], [], []
original = ORIG_NAMES if ORIG_NAMES is not None else set(A['objects'])
for name, a in A['objects'].items():
    b = B['objects'].get(name)
    bucket = stops if name in original else errors
    where = ' (original room)' if name in original else ' (earlier new space)'
    if b is None:
        bucket.append('removed: ' + name + where)
        continue
    if name in ALLOW:
        continue
    for k, label in (('matrix', 'moved/rotated/scaled'), ('data', 'mesh/data swapped'), ('geo', 'geometry edited'),
                     ('materials', 'materials changed'), ('modifiers', 'modifiers changed'), ('parent', 'parent changed')):
        if a.get(k) != b.get(k):
            bucket.append('%s: %s%s' % (name, label, where))

approved = {e.split(' | ')[0] for e in B['approved']}
approved |= {('M_' + x) if not x.startswith('M_') else x for x in approved}
new_mats = sorted(set(B['materials']) - set(A['materials']))
for m in new_mats:
    if re.search(r'\.\d{3}$', m):
        stops.append('material copy instead of reuse: ' + m)
    elif m not in approved:
        stops.append('new material without the user\'s approval: ' + m)
    elif not m.startswith('M_'):
        errors.append('material naming (M_): ' + m)

new_objs = sorted(set(B['objects']) - set(A['objects']))
scene_root = B['scene']
for n in new_objs:
    o = B['objects'][n]
    if o['type'] == 'CAMERA' and not n.startswith(CAM_PREFIX):
        errors.append('camera naming (CAM_/ELEV_/PLAN_/ANIM_): ' + n)
    elif o['type'] not in ('CAMERA',) and not n.startswith(('FOCUS_',) + CAM_PREFIX) and not re.match(r'^[A-Z][A-Za-z0-9]*_[A-Za-z0-9_]+', n):
        warnings.append('object naming (Space_Element): ' + n)
    if re.search(r'\.\d{3}$', n):
        warnings.append('auto-numbered name (rename it): ' + n)
    if o['collections'] in ([scene_root], ['Scene Collection'], []):
        errors.append('not in a space collection: ' + n)

groups = {}
for n in new_objs:
    o = B['objects'][n]
    if o['type'] == 'MESH' and o.get('shape'):
        groups.setdefault(tuple(o['shape']), []).append(n)
for key, names in groups.items():
    datas = {B['objects'][n]['data'] for n in names}
    if len(names) > 1 and len(datas) > 1:
        warnings.append('identical geometry, not instanced (%d objects, %d meshes): %s' % (len(names), len(datas), ', '.join(names[:6])))

inst_new = sum(1 for n in new_objs if B['objects'][n]['type'] == 'MESH' and
               sum(1 for m in B['objects'].values() if m.get('data') == B['objects'][n]['data']) > 1)
result = 'STOP' if stops else 'FIX' if errors else 'PASS'
new_colls = sorted({c for n in new_objs for c in B['objects'][n]['collections']} - {scene_root, 'Scene Collection'})
removed = sum(e.startswith('removed') for e in errors + stops)
print('audit %s -> %s' % (PREV, NEW))
print('  previous objects kept: %d/%d   new objects: %d (instanced %d)   new materials: %s' % (
    len(A['objects']) - removed, len(A['objects']), len(new_objs), inst_new, new_mats or 'none'))
if B['approved']:
    print('  approved exceptions: ' + '; '.join(B['approved']))
for e in stops:
    print('  STOP    ' + e)
for e in errors:
    print('  FIX     ' + e)
for w in warnings[:40]:
    print('  warning ' + w)
print('  RESULT: ' + {'PASS': 'PASS', 'FIX': 'FIX (%d) - fix and re-run' % len(errors),
                      'STOP': "STOP (%d) - needs the user's approval" % len(stops)}[result] + ('  %d warnings' % len(warnings) if warnings else ''))
if JSON_OUT:
    json.dump({'result': result, 'stops': stops, 'errors': errors, 'warnings': warnings, 'new_objects': new_objs,
               'new_collections': new_colls, 'new_materials': new_mats, 'previous': PREV, 'new': NEW},
              open(JSON_OUT, 'w'), indent=1, ensure_ascii=False)
sys.exit({'PASS': 0, 'FIX': 1, 'STOP': 2}[result])
