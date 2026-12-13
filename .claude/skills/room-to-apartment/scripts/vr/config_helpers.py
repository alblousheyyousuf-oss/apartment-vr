"""Draft the project-specific parts of vr_config.json from the final .blend, for you to review and paste.

    python3 config_helpers.py <final.blend> spots       # still cameras -> spots [name, x, y, facing]
    python3 config_helpers.py <final.blend> looks       # exposure / white balance stored on each still camera
    python3 config_helpers.py <final.blend> materials   # candidates: glass, mirror, backplate, see-through
    python3 config_helpers.py <final.blend> doors       # door leaves (+ their centre) to open for walking

Zones (x0, x1, y0, y1 per space) come from the approved plan of phase 2; their exposure / white balance from
'looks'. Nothing here is written to the config: read it, choose, paste.
"""
import json
import math
import re
import sys

import bpy

a = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else sys.argv[1:]
bpy.ops.wm.open_mainfile(filepath=a[0])
what = a[1] if len(a) > 1 else 'spots'
sc = bpy.context.scene
stills = sorted((o for o in sc.objects if o.type == 'CAMERA' and o.data.type == 'PERSP' and o.name.startswith('CAM_')),
                key=lambda o: o.name)
if what == 'spots':
    rows = []
    for o in stills:
        fwd = o.matrix_world.to_3x3().col[2] * -1
        heading = round(math.degrees(math.atan2(fwd.y, fwd.x)))
        name = re.sub(r'^CAM_\d*_?|_Perspective$', '', o.name).replace('_', ' ')
        rows.append([name, round(o.matrix_world.translation.x, 2), round(o.matrix_world.translation.y, 2), heading])
    print(json.dumps(rows, ensure_ascii=False))
elif what == 'looks':
    vs = sc.view_settings
    base = {'exposure': round(vs.exposure, 2), 'white_balance': round(getattr(vs, 'white_balance_temperature', 0))
            if getattr(vs, 'use_white_balance', False) else None, 'tint': round(getattr(vs, 'white_balance_tint', 0), 2)}
    print('scene:', json.dumps(base))
    for o in stills:
        print(o.name, json.dumps({'exposure': o.get('exposure', base['exposure']), 'white_balance': o.get('white_balance', base['white_balance'])}))
elif what == 'materials':
    out = {'special_materials': {}, 'opacity': {}}
    for m in bpy.data.materials:
        if not m.users or not m.node_tree:
            continue
        nodes = m.node_tree.nodes
        n = m.name.lower()
        p = next((x for x in nodes if x.bl_idname == 'ShaderNodeBsdfPrincipled'), None)
        if 'mirror' in n or (p and p.inputs['Metallic'].default_value > 0.9 and p.inputs['Roughness'].default_value < 0.05 and 'mirror' in n):
            out['special_materials'][m.name] = 'mirror'
        elif 'glass' in n or any(x.bl_idname == 'ShaderNodeBsdfGlass' for x in nodes):
            out['special_materials'][m.name] = 'glass'
            out['opacity'][m.name] = 0.1
        elif 'backplate' in n:
            out['special_materials'][m.name] = 'backplate'
        elif any(x.bl_idname == 'ShaderNodeBsdfTransparent' for x in nodes) or re.search(r'sheer|voile|mesh|lace|net', n):
            out['opacity'][m.name] = 0.6
    print(json.dumps(out, ensure_ascii=False, indent=1))
elif what == 'doors':
    for o in sc.objects:
        if o.type == 'MESH' and re.search(r'door', o.name, re.I) and re.search(r'leaf', o.name, re.I):
            c = o.matrix_world.translation
            print(json.dumps([o.name, [round(c.x, 2), round(c.y, 2)]]), ' <- replace the point with one inside the room it should open into')
