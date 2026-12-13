"""Low-res storyboard stills (first / middle / last frame of every animation camera) in one Blender session,
for approval before any long render.

    python3 storyboard.py <file.blend> <out_dir> [--only ANIM_01,ANIM_02] [--res 384x216] [--samples 8]

Vertical cameras (name ending in _V) render from the scene in their custom property 'scene' if set, otherwise
from a scene whose name ends in '_Vertical', at the swapped resolution. A camera can set 'storyboard_mid'
(absolute frame) to choose its middle still, e.g. the moment a door is half open.
"""
import os
import sys
import time

import bpy

a = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else sys.argv[1:]
BLEND, OUTD = a[0], a[1]
ONLY = set(a[a.index('--only') + 1].split(',')) if '--only' in a else None
RX, RY = map(int, (a[a.index('--res') + 1] if '--res' in a else '384x216').split('x'))
SPP = int(a[a.index('--samples') + 1]) if '--samples' in a else 8
os.makedirs(OUTD, exist_ok=True)
bpy.ops.wm.open_mainfile(filepath=BLEND)
main = bpy.context.scene
vert = next((s for s in bpy.data.scenes if s.name.endswith('_Vertical')), None)
for sc, (rx, ry) in ((main, (RX, RY)), (vert, (RY, RX))):
    if sc is None:
        continue
    r = sc.render
    r.resolution_x, r.resolution_y, r.resolution_percentage = rx, ry, 100
    r.use_motion_blur = False
    r.use_persistent_data = True
    r.image_settings.file_format, r.image_settings.color_mode = 'PNG', 'RGB'
    r.engine = 'CYCLES'
    sc.cycles.samples, sc.cycles.adaptive_threshold, sc.cycles.use_denoising = SPP, 0.05, True
cams = sorted([o for o in bpy.data.objects if o.type == 'CAMERA' and 'anim_range' in o], key=lambda o: (o['anim_range'][0], o.name))
for cam in cams:
    if ONLY and cam.name not in ONLY:
        continue
    s, e = cam['anim_range']
    mid = int(cam.get('storyboard_mid', (s + e) // 2))
    sc = bpy.data.scenes.get(cam.get('scene', '')) or (vert if cam.name.endswith('_V') and vert else main)
    for tag, fr in (('a', s), ('b', mid), ('c', e)):
        t0 = time.time()
        sc.camera = cam
        sc.frame_start = sc.frame_end = fr               # one-frame animation render evaluates the scene correctly
        sc.render.filepath = os.path.join(OUTD, '%s_%s_' % (cam.name, tag))
        bpy.ops.render.render(animation=True, scene=sc.name)
        print('SB %s %d %.1fs' % (cam.name, fr, time.time() - t0), flush=True)
