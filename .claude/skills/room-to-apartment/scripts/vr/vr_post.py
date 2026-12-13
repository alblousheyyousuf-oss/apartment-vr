"""Post-process the bakes into web textures.
    python3 vr_post.py lm <atlas>     work/lm<atlas>_p0.exr + lm<atlas>_normal.exr -> site/lm<atlas>.hdr (dilated, OIDN-denoised)
    python3 vr_post.py albedo         work/albedo.exr -> site/albedo.jpg (dilated, sRGB)
    python3 vr_post.py env <name>     work/env_<name>.exr -> site/env_<name>.hdr
"""
import os
import subprocess
import sys

import bpy
import numpy as np
from PIL import Image

from vr_config import WORK, SITE, DENOISE_PYTHON as BPY42
args = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else sys.argv[1:]


def load(path):
    img = bpy.data.images.load(path)
    w, h = img.size
    a = np.array(img.pixels[:], np.float32).reshape(h, w, 4)
    bpy.data.images.remove(img)
    return a                                   # blender order: row 0 = bottom


def save_float(a, path, fmt):
    h, w = a.shape[:2]
    img = bpy.data.images.new('o', w, h, float_buffer=True, alpha=True)
    img.pixels = a.astype(np.float32).ravel()
    img.filepath_raw = path
    img.file_format = fmt
    if hasattr(img, 'use_half_precision'):
        img.use_half_precision = False
    img.save()
    bpy.data.images.remove(img)


def _rle(row):
    out = bytearray()
    n = len(row)
    cut = np.flatnonzero(np.diff(row)) + 1
    starts = np.concatenate([[0], cut]); lens = np.diff(np.concatenate([starts, [n]]))
    lit = bytearray()

    def flush():
        i = 0
        while i < len(lit):
            chunk = lit[i:i + 128]
            out.append(len(chunk)); out.extend(chunk); i += 128
        lit.clear()
    for st, ln in zip(starts.tolist(), lens.tolist()):
        v = int(row[st])
        if ln >= 4:
            flush()
            while ln > 0:
                k = min(ln, 127); out.append(128 + k); out.append(v); ln -= k
        else:
            lit.extend([v] * ln)
    flush()
    return bytes(out)


def write_hdr(path, rgb):
    """rgb: float (H, W, 3) scene-linear, row 0 = top. Writes Radiance RGBE with RLE, values untouched."""
    H, W = rgb.shape[:2]
    rgb = np.maximum(rgb.astype(np.float64), 0)
    m = rgb.max(-1)
    mant, ex = np.frexp(m)
    ok = m > 1e-32
    scale = np.where(ok, mant * 256.0 / np.where(ok, m, 1), 0)
    q = np.zeros((H, W, 4), np.uint8)
    q[..., :3] = np.clip(np.floor(rgb * scale[..., None]), 0, 255)
    q[..., 3] = np.where(ok, ex + 128, 0)
    parts = [b'#?RADIANCE\nFORMAT=32-bit_rle_rgbe\n\n-Y %d +X %d\n' % (H, W)]
    hdr = bytes([2, 2, W >> 8, W & 255])
    for y in range(H):
        parts.append(hdr)
        for c in range(4):
            parts.append(_rle(q[y, :, c]))
    open(path, 'wb').write(b''.join(parts))


def read_hdr(path):
    data = open(path, 'rb').read()
    i = data.index(b'\n\n') + 2
    j = data.index(b'\n', i)
    _, H, _, W = data[i:j].split(); H, W = int(H), int(W)
    p = j + 1
    q = np.zeros((H, W, 4), np.uint8)
    for y in range(H):
        p += 4
        for c in range(4):
            x = 0
            while x < W:
                n = data[p]; p += 1
                if n > 128:
                    q[y, x:x + n - 128, c] = data[p]; p += 1; x += n - 128
                else:
                    q[y, x:x + n, c] = np.frombuffer(data[p:p + n], np.uint8); p += n; x += n
    e = q[..., 3].astype(np.int32)
    f = np.where(e > 0, np.ldexp(1.0, e - 136), 0)
    return q[..., :3] * f[..., None]


def dilate(a, iters):
    """Grow covered texels (alpha > 0) outward into empty space, averaging covered neighbours."""
    rgb = a[..., :3].copy()
    m = a[..., 3] > 0
    for _ in range(iters):
        acc = np.zeros_like(rgb)
        cnt = np.zeros(m.shape, np.float32)
        for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)):
            sm = np.roll(np.roll(m, dy, 0), dx, 1)
            sr = np.roll(np.roll(rgb, dy, 0), dx, 1)
            acc += sr * sm[..., None]
            cnt += sm
        grow = (~m) & (cnt > 0)
        rgb[grow] = acc[grow] / cnt[grow][:, None]
        m = m | grow
    out = np.concatenate([rgb, m[..., None].astype(np.float32)], -1)
    return out


DENOISE = r'''
import bpy, sys, numpy as np
src, nrm, dst, S = sys.argv[-4], sys.argv[-3], sys.argv[-2], int(sys.argv[-1])
bpy.ops.wm.read_factory_settings(use_empty=True)
sc = bpy.context.scene
sc.render.engine = 'CYCLES'; sc.cycles.samples = 1
sc.render.resolution_x = sc.render.resolution_y = S; sc.render.resolution_percentage = 100
def img(name, arr):
    im = bpy.data.images.new(name, S, S, float_buffer=True, alpha=True)
    im.colorspace_settings.name = 'Linear Rec.709'
    im.pixels = arr.astype(np.float32).ravel(); im.update(); return im
sc.use_nodes = True; nt = sc.node_tree
for n in list(nt.nodes): nt.nodes.remove(n)
a = nt.nodes.new('CompositorNodeImage'); a.image = img('a', np.load(src))
b = nt.nodes.new('CompositorNodeImage'); b.image = img('b', np.load(nrm))
d = nt.nodes.new('CompositorNodeDenoise'); d.prefilter = 'ACCURATE'; d.use_hdr = True
v = nt.nodes.new('CompositorNodeViewer')
c = nt.nodes.new('CompositorNodeComposite')
nt.links.new(a.outputs['Image'], d.inputs['Image']); nt.links.new(b.outputs['Image'], d.inputs['Normal'])
nt.links.new(d.outputs['Image'], v.inputs['Image']); nt.links.new(d.outputs['Image'], c.inputs['Image'])
st = sc.render.image_settings; st.file_format = 'OPEN_EXR'; st.color_depth = '32'; st.color_mode = 'RGBA'
sc.view_settings.view_transform = 'Standard'; sc.view_settings.look = 'None'; sc.view_settings.exposure = 0
sc.render.filepath = dst + '.exr'
bpy.ops.render.render(write_still=True)
im = bpy.data.images.load(dst + '.exr')
out = np.array(im.pixels[:], np.float32).reshape(S, S, 4)
np.save(dst, out)
src_a = np.load(src)
print('DENOISED', dst, 'in', src_a[..., :3].mean(axis=(0, 1)).round(4), 'out', out[..., :3].mean(axis=(0, 1)).round(4))
'''


if args[0] == 'merge':
    # combine the original bake with the higher-sample re-bake of the noisy faces (sample-count weighted)
    g, w_old, w_new = int(args[1]), float(args[2]), float(args[3])
    base = WORK + '/lm%d_p0_64.exr' % g
    if not os.path.exists(base):
        os.rename(WORK + '/lm%d_p0.exr' % g, base)
    old = load(base); new = load(WORK + '/lm%d_sub.exr' % g)
    m = new[..., 3] > 0
    out = old.copy()
    out[..., :3] = np.where(m[..., None], (w_old * old[..., :3] + w_new * np.maximum(new[..., :3], 0)) / (w_old + w_new), old[..., :3])
    out[..., 3] = 1.0          # bake alpha is fractional on island edges; keep RGB exactly as baked
    save_float(out, WORK + '/lm%d_p0.exr' % g, 'OPEN_EXR')
    chk = load(WORK + '/lm%d_p0.exr' % g)
    print('merged atlas %d: %.2fM texels re-baked; old mean there %s new %s; file err %.2e' % (
        g, m.sum() / 1e6, old[..., :3][m].mean(0).round(4), np.maximum(new[..., :3], 0)[m].mean(0).round(4),
        np.abs(chk[..., :3] - out[..., :3]).max()))
    sys.exit(0)

if args[0] == 'lm':
    g = int(args[1])
    a = load(WORK + '/lm%d_p0.exr' % g)
    n = load(WORK + '/lm%d_normal.exr' % g)
    S = a.shape[0]
    cov = a[..., :3].max(-1) > 0             # baked lighting is never exactly black; gutters are
    a[..., 3] = cov
    n[..., 3] = cov
    print('lightmap %d: %.2fM texels, mean %.3f, p99.9 %.2f' % (g, cov.sum() / 1e6, a[..., :3][cov].mean(),
                                                               np.percentile(a[..., :3][cov], 99.9)))
    a = dilate(a, 6)
    n[..., :3] = np.where(cov[..., None], n[..., :3] * 2 - 1, 0)   # baked normals are stored as 0..1
    n = dilate(n, 6)
    np.save(WORK + '/lm%d_dil.npy' % g, a)
    np.save(WORK + '/lm%d_nrm.npy' % g, n)
    open(WORK + '/denoise.py', 'w').write(DENOISE)
    r = subprocess.run([BPY42, WORK + '/denoise.py', WORK + '/lm%d_dil.npy' % g, WORK + '/lm%d_nrm.npy' % g,
                        WORK + '/lm%d_dn.npy' % g, str(S)], capture_output=True, text=True)
    print([l for l in r.stdout.splitlines() if 'DENOISED' in l] or r.stderr[-800:])
    d = np.load(WORK + '/lm%d_dn.npy' % g)
    d[..., :3] = np.maximum(d[..., :3], 0)
    d[..., 3] = 1
    # keep the denoised value inside islands, dilated value in the gutters
    m = a[..., 3] > 0
    out = np.where(m[..., None], d, a)
    out[..., 3] = 1
    write_hdr(SITE + '/lm%d.hdr' % g, out[::-1, :, :3])          # row 0 = top
    chk = read_hdr(SITE + '/lm%d.hdr' % g)[::-1]
    lit = m
    print('in  mean', out[..., :3][lit].mean(0).round(4), ' R/B %.2f' % (out[..., 0][lit].mean() / out[..., 2][lit].mean()))
    print('out mean', chk[lit].mean(0).round(4), ' max rel err %.4f' % (np.abs(chk[lit] - out[..., :3][lit]).max() / max(out[..., :3][lit].max(), 1e-9)))
    print('saved', SITE + '/lm%d.hdr' % g, os.path.getsize(SITE + '/lm%d.hdr' % g) // 1024, 'KB')

elif args[0] == 'albedo':
    import glob
    parts = sorted(glob.glob(WORK + '/albedo_*.exr')) or [WORK + '/albedo.exr']
    a = None
    for f in parts:
        b = load(f)
        b[..., 3] = b[..., :3].max(-1) > 0      # textured albedo is never exactly black; empty texels are
        a = b if a is None else np.where((b[..., 3] > 0)[..., None], b, a)
    print('albedo: %.1fM texels' % ((a[..., 3] > 0).sum() / 1e6))
    a = dilate(a, 10)
    rgb = np.clip(a[..., :3], 0, 1)
    srgb = np.where(rgb <= 0.0031308, rgb * 12.92, 1.055 * np.power(rgb, 1 / 2.4) - 0.055)
    im = Image.fromarray(np.round(srgb[::-1] * 255).astype(np.uint8), 'RGB')   # row 0 = top
    im.save(SITE + '/albedo.jpg', quality=90, optimize=False, subsampling=0)
    print('saved albedo.jpg', os.path.getsize(SITE + '/albedo.jpg') // 1024, 'KB')

elif args[0] == 'env':
    name = args[1]
    a = load(WORK + '/env_%s.exr' % name)
    a[..., 3] = 1
    save_float(np.maximum(a, 0), SITE + '/env_%s.hdr' % name, 'HDR')
    print('saved env', name, os.path.getsize(SITE + '/env_%s.hdr' % name) // 1024, 'KB')
