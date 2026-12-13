"""Fast preview of one camera (low quality on purpose: previews are for approval, not delivery).

    python3 render_preview.py <file.blend> <out.png> <CAMERA> [--res 960x540] [--samples 16]
                              [--exposure E] [--wb K] [--hide REGEX] [--transparent] [--engine cycles|eevee]

Exposure / white balance come from the camera's custom properties 'exposure' and 'white_balance' (set by
lib_build.camera) unless given here. EEVEE needs a GPU: on a machine without one, keep the default (Cycles).
"""
import re
import sys

import bpy

a = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else sys.argv[1:]
BLEND, OUT, CAM = a[0], a[1], a[2]


def opt(k, d=None):
    return a[a.index(k) + 1] if k in a else d


RX, RY = map(int, opt('--res', '960x540').split('x'))
bpy.ops.wm.open_mainfile(filepath=BLEND)
sc = bpy.context.scene
cam = bpy.data.objects[CAM]
sc.camera = cam
hide = opt('--hide')
if hide:
    for o in bpy.data.objects:
        if re.search(hide, o.name):
            o.hide_render = True
r = sc.render
r.resolution_x, r.resolution_y, r.resolution_percentage = RX, RY, 100
r.film_transparent = '--transparent' in a
if opt('--engine', 'cycles') == 'eevee':
    r.engine = 'BLENDER_EEVEE_NEXT' if (4, 2) <= bpy.app.version[:2] < (5, 0) else 'BLENDER_EEVEE'
else:
    r.engine = 'CYCLES'
    sc.cycles.samples = int(opt('--samples', 16))
    sc.cycles.adaptive_threshold = 0.05
    sc.cycles.use_denoising = True
vs = sc.view_settings
e = opt('--exposure')
vs.exposure = float(e) if e is not None else float(cam.get('exposure', vs.exposure))
wb = opt('--wb')
if hasattr(vs, 'white_balance_temperature') and (wb is not None or 'white_balance' in cam):
    vs.use_white_balance = True
    vs.white_balance_temperature = float(wb) if wb is not None else float(cam['white_balance'])
r.image_settings.file_format = 'PNG'
r.image_settings.color_mode = 'RGBA' if r.film_transparent else 'RGB'
r.filepath = OUT
bpy.ops.render.render(write_still=True)
print('PREVIEW', OUT, flush=True)
