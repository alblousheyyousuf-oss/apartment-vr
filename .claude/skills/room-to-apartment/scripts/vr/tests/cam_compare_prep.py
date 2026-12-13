"""Camera poses of the still cameras, in the viewer's coordinates (work/cams.json), for viewer-vs-Cycles checks."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
from vr_config import CFG, BLEND, WORK
import bpy, math, json
from mathutils import Matrix
bpy.ops.wm.open_mainfile(filepath=BLEND)
conv = Matrix.Rotation(-math.pi / 2, 4, 'X')
out = {}
for n in CFG.get('compare_cameras', [o.name for o in bpy.data.objects if o.type == 'CAMERA' and o.name.startswith('CAM_')]):
    o = bpy.data.objects.get(n)
    if not o:
        continue
    c = o.data
    M = conv @ o.matrix_world
    loc, q, _ = M.decompose()
    hfov = 2 * math.atan(c.sensor_width / 2 / c.lens)
    vfov = 2 * math.atan(math.tan(hfov / 2) * 9 / 16)
    vs = bpy.context.scene.view_settings
    wb0 = vs.white_balance_temperature if getattr(vs, 'use_white_balance', False) else None
    out[n] = {'p': list(loc), 'q': [q.x, q.y, q.z, q.w], 'fov': math.degrees(vfov), 'shift': [c.shift_x, c.shift_y],
              'lens': c.lens, 'exp': o.get('exposure', vs.exposure), 'wb': o.get('white_balance', wb0)}
    print(n, 'lens', round(c.lens, 1), 'shift', round(c.shift_x, 3), round(c.shift_y, 3), 'fit', c.sensor_fit, 'exp', o.get('exposure'), 'wb', o.get('white_balance'))
json.dump(out, open(WORK + '/cams.json', 'w'))
