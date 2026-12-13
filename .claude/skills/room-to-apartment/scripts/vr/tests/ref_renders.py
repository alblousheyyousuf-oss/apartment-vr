"""Cycles reference stills of the same (VR-state) scene for side-by-side checks with the headset viewer."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
from vr_config import WORK, scene, CFG
import bpy, json
bpy.ops.wm.open_mainfile(filepath=WORK + '/vr_prep.blend')
sc = scene(bpy)
sc.timeline_markers.clear()          # markers would switch the render to the animation cameras
sc.animation_data_clear()            # keyed per-shot exposure / white balance
cams = json.load(open(WORK + '/cams.json'))
src = {}
import math
from mathutils import Matrix, Quaternion, Vector
conv_inv = Matrix.Rotation(math.pi / 2, 4, 'X')
cd = bpy.data.cameras.new('ref'); cd.sensor_width = 36; cd.sensor_fit = 'HORIZONTAL'; cd.clip_start = 0.05
co = bpy.data.objects.new('ref', cd); sc.collection.objects.link(co); sc.camera = co
r = sc.render; r.resolution_x, r.resolution_y, r.resolution_percentage = 640, 360, 100
r.engine = 'CYCLES'; sc.cycles.samples = 32; sc.cycles.use_denoising = True; sc.cycles.denoiser = 'OPENIMAGEDENOISE'
r.use_motion_blur = False; r.image_settings.file_format = 'PNG'
for n in CFG.get('exclude_objects', []):
    o = bpy.data.objects.get(n)
    if o: o.hide_render = True
vs = sc.view_settings                # the project's own view transform, look and tint stay as they are
for name, c in cams.items():
    q = Quaternion((c['q'][3], c['q'][0], c['q'][1], c['q'][2]))
    M = conv_inv @ (Matrix.Translation(Vector(c['p'])) @ q.to_matrix().to_4x4())
    co.matrix_world = M
    cd.lens = c.get('lens', cd.lens); cd.shift_x, cd.shift_y = c.get('shift', [0.0, 0.0])
    vs.exposure = c['exp']
    if c.get('wb') and hasattr(vs, 'white_balance_temperature'):
        vs.use_white_balance = True; vs.white_balance_temperature = c['wb']
    r.filepath = WORK + '/shots/ref_%s.png' % name
    bpy.ops.render.render(write_still=True)
    print('REF', name, flush=True)
