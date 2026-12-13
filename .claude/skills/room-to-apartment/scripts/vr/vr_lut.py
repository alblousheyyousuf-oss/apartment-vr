"""Sample Blender's exact view transform + look of the project (read from its scene, or 'view_transform' / 'look'
in vr_config.json) into a 3D LUT indexed by log2 exposure around 18% grey -> site/lut.bin + lut.json.
White balance and exposure are applied in the shader before it."""
import bpy, numpy as np, json
from vr_config import SITE, CFG, BLEND, scene as _scene
from PIL import Image
N, EVMIN, EVMAX = 33, -10.0, 7.0
VT, LOOK = CFG.get('view_transform'), CFG.get('look')
if not VT:
    bpy.ops.wm.open_mainfile(filepath=BLEND, load_ui=False)
    _vs = _scene(bpy).view_settings
    VT, LOOK = _vs.view_transform, _vs.look
print('LUT for', VT, '/', LOOK)
bpy.ops.wm.read_factory_settings(use_empty=True)
sc = bpy.context.scene
vs = sc.view_settings
sc.display_settings.display_device = 'sRGB'
vs.view_transform = VT; vs.look = LOOK or 'None'; vs.exposure = 0.0; vs.gamma = 1.0
vs.use_curve_mapping = False; vs.use_white_balance = False
v = 0.18 * 2.0 ** (EVMIN + (EVMAX - EVMIN) * np.arange(N) / (N - 1))
r, g, b = np.meshgrid(v, v, v, indexing='xy')          # shape (N(g), N(r), N(b))
# image W = N*N (x = r + N*g), H = N (y = b), blender rows start at the bottom
W, H = N * N, N
px = np.zeros((H, W, 4), np.float32); px[..., 3] = 1
for bi in range(N):
    for gi in range(N):
        px[bi, gi * N:(gi + 1) * N, 0] = v
        px[bi, gi * N:(gi + 1) * N, 1] = v[gi]
        px[bi, gi * N:(gi + 1) * N, 2] = v[bi]
img = bpy.data.images.new('lut', W, H, float_buffer=True)
img.pixels = px.ravel()
s = sc.render.image_settings; s.file_format = 'PNG'; s.color_mode = 'RGB'; s.color_depth = '16'
img.save_render(filepath='/tmp/lut16.png', scene=sc)
out = np.asarray(Image.open('/tmp/lut16.png')).astype(np.float64)
out = out / (65535.0 if out.max() > 255 else 255.0)
out = out[::-1]                                         # back to blender row order (y = b)
lut = np.zeros((N, N, N, 4), np.uint8)                  # [b][g][r]
for bi in range(N):
    for gi in range(N):
        lut[bi, gi, :, :3] = np.round(out[bi, gi * N:(gi + 1) * N, :3] * 255)
lut[..., 3] = 255
lut.tofile(SITE + '/lut.bin')
mid = lut[int(round((0 - EVMIN) / (EVMAX - EVMIN) * (N - 1)))] if False else None
grey_t = (np.log2(0.18 / 0.18) - EVMIN) / (EVMAX - EVMIN) * (N - 1)
print("LUT", lut.shape, "grey 18% ->", out[int(round(grey_t)), int(round(grey_t)) * N + int(round(grey_t)), :3].round(3), "white(1.0) ->", "ok")
json.dump({'N': N, 'evmin': EVMIN, 'evmax': EVMAX}, open(SITE + '/lut.json', 'w'))
