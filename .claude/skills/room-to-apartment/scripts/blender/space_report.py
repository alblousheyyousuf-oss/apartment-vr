"""Fast mode: the single report sent after all spaces are built - one row per new space with its size, the
materials it uses and the audit result of the version that added it.

    python3 space_report.py <original.blend> <final.blend> <out.md> [audit_v02.json audit_v03.json ...]

The audits come from audit_version.py --json (one per version, in order). A space is a collection that holds
objects which are not in the original room. Size and area come from its floor objects (name contains 'floor':
the up-facing faces, so walls and rugs do not count); without one, the footprint of all its meshes is used and
the numbers are marked ≈. Materials = the codes used by its objects (all of them already in the design, or the approved exceptions).
Columns are in Arabic for the message: المساحة، المقاس، المساحة م²، الخامات المستخدمة، نتيجة الفحص.
"""
import json
import os
import re
import sys

import bpy
from mathutils import Vector

a = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else sys.argv[1:]
ORIG, FINAL, OUT = a[0], a[1], a[2]
AUDITS = [json.load(open(p, encoding='utf-8')) for p in a[3:]]
SKIP = re.compile(r'(camera|cameras|animation|anim|probe|light|lighting)$', re.I)

bpy.ops.wm.open_mainfile(filepath=ORIG)
orig = set(bpy.context.scene.objects.keys())
orig_mats = {m.name for m in bpy.data.materials}
bpy.ops.wm.open_mainfile(filepath=FINAL)
sc = bpy.context.scene

result_of = {}                       # collection -> (version file, result)
for au in AUDITS:
    for c in au.get('new_collections', []):
        result_of[c] = (os.path.basename(au.get('new', '')), au.get('result', '?'),
                        len(au.get('stops', [])) + len(au.get('errors', [])))

def floor_area(o):
    """Area of the up-facing faces of an object, in world space (m2)."""
    mw = o.matrix_world
    tot = 0.0
    for p in o.data.polygons:
        vs = [mw @ o.data.vertices[i].co for i in p.vertices]
        n = Vector((0.0, 0.0, 0.0))
        for i in range(1, len(vs) - 1):
            n += (vs[i] - vs[0]).cross(vs[i + 1] - vs[0])
        if n.length > 1e-9 and n.z / n.length > 0.9:
            tot += n.length / 2.0
    return tot


rows = []
for c in bpy.data.collections:
    obs = [o for o in c.all_objects if o.name in sc.objects and o.name not in orig]
    meshes = [o for o in obs if o.type == 'MESH']
    if not meshes or SKIP.search(re.sub(r'^\d+_', '', c.name)):
        continue
    floors = [o for o in meshes if re.search('floor', o.name, re.I)]
    lo, hi = Vector((1e9, 1e9, 1e9)), Vector((-1e9, -1e9, -1e9))
    for o in floors or meshes:
        for v in o.bound_box:
            p = o.matrix_world @ Vector(v)
            lo, hi = Vector(map(min, lo, p)), Vector(map(max, hi, p))
    mats = sorted({s.material.name for o in meshes for s in o.material_slots if s.material})
    new = [m for m in mats if m not in orig_mats]
    ver, res, n = result_of.get(c.name, ('', 'not audited', 0))
    area = sum(floor_area(o) for o in floors) if floors else (hi.x - lo.x) * (hi.y - lo.y)
    rows.append((c.name, hi.x - lo.x, hi.y - lo.y, area, '' if floors else '≈', mats, new, ver, res, n))

L = ['| المساحة | المقاس (م) | المساحة م² | الخامات المستخدمة | نتيجة الفحص |', '|---|---|---|---|---|']
for name, w, d, area, approx, mats, new, ver, res, n in rows:
    shown = ', '.join(mats[:6]) + (' +%d' % (len(mats) - 6) if len(mats) > 6 else '')
    if new:
        shown += ' — جديدة: ' + ', '.join(new)
    verdict = {'PASS': 'ناجح', 'FIX': 'يحتاج تصليح', 'STOP': 'ينتظر موافقتك'}.get(res, res)
    L.append('| %s | %s%.2f × %.2f | %s%.1f | %s | %s%s |' % (re.sub(r'^\d+_', '', name), approx, w, d, approx, area, shown, verdict,
                                                       (' (%s)' % ver) if ver else ''))
open(OUT, 'w', encoding='utf-8').write('\n'.join(L) + '\n')
print('\n'.join(L))
