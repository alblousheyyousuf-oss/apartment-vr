"""Frame-by-frame check of every animation camera (objects with the custom property 'anim_range').

    python3 verify_anim.py <file.blend> --max-speed <m/s> --max-turn <deg> --ease <frames> [--clearance 0.25]
                           [--skip REGEX] [--rest previous.blend OBJ1,OBJ2]

Per shot: frames, lens, peak speed (m/s), total turn (deg), worst pitch from level and roll, share of the
travel inside the first/last --ease frames, nearest geometry over the whole move and any frame where the camera
is inside a mesh. Each rule is marked OK/!!. The three limits come from the shot sheet and are required
(مثال من مشروع الشقة: --max-speed 0.4 --max-turn 15 --ease 12); speeds use the scene's fps. --rest checks that design objects that only move inside one shot
(a door, a sliding pane) are back at their rest pose outside it.
"""
import re
import sys
from math import degrees, atan2

import bpy
from mathutils import Vector
from mathutils.bvhtree import BVHTree

a = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else sys.argv[1:]


def opt(k, d):
    return type(d)(a[a.index(k) + 1]) if k in a else d


def need(k, kind):
    if k not in a:
        sys.exit('verify_anim: give the shot sheet\'s %s (مثال من مشروع الشقة: --max-speed 0.4 --max-turn 15 --ease 12)' % k)
    return kind(a[a.index(k) + 1])


BLEND = a[0]
VMAX, TURN, EASE = need('--max-speed', float), need('--max-turn', float), need('--ease', int)
CLEAR = opt('--clearance', 0.25)
SKIP = re.compile(opt('--skip', r'^(Exterior|ANIM_|FOCUS_|EEVEE_)'))   # Exterior: مثال من مشروع الشقة (its outside objects)
rest = {}
if '--rest' in a:
    i = a.index('--rest')
    bpy.ops.wm.open_mainfile(filepath=a[i + 1])
    rest = {n: bpy.data.objects[n].matrix_world.copy() for n in a[i + 2].split(',')}
bpy.ops.wm.open_mainfile(filepath=BLEND)
sc = bpy.context.scene
fps = sc.render.fps / sc.render.fps_base
cams = sorted([o for o in bpy.data.objects if o.type == 'CAMERA' and 'anim_range' in o], key=lambda o: (o['anim_range'][0], o.name))
meshes = [o for o in bpy.data.objects if o.type == 'MESH' and not SKIP.search(o.name) and o.visible_get()]


def wbbox(o):
    P = [o.matrix_world @ Vector(c) for c in o.bound_box]
    return Vector([min(p[i] for p in P) for i in range(3)]), Vector([max(p[i] for p in P) for i in range(3)])


def inside(tree, p, d):
    n, q = 0, p.copy()
    for _ in range(64):
        hit = tree.ray_cast(q, d)
        if hit[0] is None:
            break
        n += 1
        q = hit[0] + d * 1e-4
    return n % 2 == 1


ok = lambda c: 'OK' if c else '!!'
print('%-10s %-11s %5s %9s %8s %7s %7s %7s %7s %8s  nearest / inside' % ('camera', 'frames', 'lens', 'v max', 'turn', 'pitch', 'roll',
                                                                       'first', 'last', 'clear'))
dg = bpy.context.evaluated_depsgraph_get()
bad = 0
for cam in cams:
    s, e = cam['anim_range']
    P, Y, pit, rol = [], [], [], []
    for fr in range(s, e + 1):
        sc.frame_set(fr)
        M = cam.matrix_world
        P.append(M.translation.copy())
        fwd = (M.to_3x3() @ Vector((0, 0, -1))).normalized()
        xax = (M.to_3x3() @ Vector((1, 0, 0))).normalized()
        Y.append(degrees(atan2(fwd.y, fwd.x)))
        pit.append(degrees(fwd.z))
        rol.append(degrees(abs(xax.z)))
    sp = [(P[i + 1] - P[i]).length * fps for i in range(len(P) - 1)] or [0]
    total = sum((P[i + 1] - P[i]).length for i in range(len(P) - 1))
    turn = max(Y) - min(Y)
    f_e = sum((P[i + 1] - P[i]).length for i in range(min(EASE, len(P) - 1))) / total * 100 if total > 1e-6 else 0
    l_e = sum((P[i + 1] - P[i]).length for i in range(max(0, len(P) - EASE - 1), len(P) - 1)) / total * 100 if total > 1e-6 else 0
    lo = Vector([min(p[i] for p in P) for i in range(3)]) - Vector((0.8, 0.8, 0.8))
    hi = Vector([max(p[i] for p in P) for i in range(3)]) + Vector((0.8, 0.8, 0.8))
    best, bname, ins = 1e9, '', []
    for o in meshes:
        A, B = wbbox(o)
        if not all(A[i] <= hi[i] and B[i] >= lo[i] for i in range(3)):
            continue
        tree = BVHTree.FromObject(o.evaluated_get(dg), dg)
        Mi = o.matrix_world.inverted()
        for k, p in enumerate(P[::3]):
            lp = Mi @ p
            hit = tree.find_nearest(lp)
            if hit[0] is not None:
                dist = (o.matrix_world @ hit[0] - p).length
                if dist < best:
                    best, bname = dist, o.name
            if k % 8 == 0 and inside(tree, lp, Vector((0, 0, 1))) and inside(tree, lp, Vector((1, 0.013, 0))):
                ins.append(o.name)
    rules = [max(sp) <= VMAX + 1e-3, turn <= TURN + 0.05, max(rol) < 0.05, best >= CLEAR and not ins]
    bad += not all(rules)
    print('%-10s %4d-%-6d %5.0f %6.3f %s %6.1f %s %6.2f %6.3f %s %6.1f%% %6.1f%% %6.2f %s  %s %s' % (
        cam.name, s, e, cam.data.lens, max(sp), ok(rules[0]), turn, ok(rules[1]), max(abs(x) for x in pit), max(rol), ok(rules[2]),
        f_e, l_e, best, ok(rules[3]), bname, ('INSIDE: ' + ','.join(sorted(set(ins)))) if ins else ''))
if rest:
    lo_f = min(c['anim_range'][0] for c in cams) if cams else sc.frame_start
    for fr in (sc.frame_start, (sc.frame_start + sc.frame_end) // 2, sc.frame_end):
        sc.frame_set(fr)
        moved = [n for n, m in rest.items() if max(abs(x - y) for ra, rb in zip(m, bpy.data.objects[n].matrix_world) for x, y in zip(ra, rb)) > 1e-5]
        print('frame %d: design objects at rest pose: %s' % (fr, 'OK' if not moved else moved))
print('markers:', [(m.name, m.frame, m.camera.name if m.camera else None) for m in sorted(sc.timeline_markers, key=lambda m: m.frame)])
print('RESULT:', 'PASS' if not bad else '%d shot(s) break a rule' % bad)
