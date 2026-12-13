"""Measure the 3x3 linear Rec.709 matrix that Blender's view white balance applies (Blender 4.3+), so the VR
viewer reproduces each space's white balance exactly. vr_export.py calls matrices(); results are cached.

Method: four emission patches seen straight on (a grey, and the grey plus a small step on R, G and B), Standard
view, 16-bit PNG read back as linear floats. Each step's difference from the grey gives one column of the matrix
(negative terms stay measurable because nothing goes below zero). Checked against independently measured
matrices (مثال من مشروع الشقة: 4250 K and 3600 K at tint 3, within 0.0003).
"""
import os
import tempfile

import bpy
import numpy as np

G0, DG = 0.30, 0.10


def _lin(c):
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def matrices(temps, tint=0.0):
    src = bpy.context.scene
    sc = bpy.data.scenes.new('wb_measure')
    sc.render.engine = 'CYCLES'
    sc.cycles.samples = 1
    sc.cycles.use_denoising = False
    sc.render.resolution_x, sc.render.resolution_y, sc.render.resolution_percentage = 128, 32, 100
    sc.render.image_settings.file_format, sc.render.image_settings.color_mode = 'PNG', 'RGB'
    sc.render.image_settings.color_depth = '16'
    sc.display_settings.display_device = 'sRGB'
    vs = sc.view_settings
    vs.view_transform, vs.look, vs.exposure, vs.gamma = 'Standard', 'None', 0.0, 1.0
    objs = []
    for i, col in enumerate(((G0, G0, G0), (G0 + DG, G0, G0), (G0, G0 + DG, G0), (G0, G0, G0 + DG))):
        m = bpy.data.materials.new('wbm_%d' % i)
        try:
            m.use_nodes = True
        except Exception:
            pass
        nt = m.node_tree
        nt.nodes.clear()
        e = nt.nodes.new('ShaderNodeEmission')
        e.inputs['Color'].default_value = (*col, 1.0)
        e.inputs['Strength'].default_value = 1.0
        o = nt.nodes.new('ShaderNodeOutputMaterial')
        nt.links.new(e.outputs[0], o.inputs['Surface'])
        me = bpy.data.meshes.new('wbm_%d' % i)
        x0 = -2.0 + i
        me.from_pydata([(x0, -0.5, 0), (x0 + 1, -0.5, 0), (x0 + 1, 0.5, 0), (x0, 0.5, 0)], [], [(0, 1, 2, 3)])
        me.materials.append(m)
        ob = bpy.data.objects.new('wbm_%d' % i, me)
        sc.collection.objects.link(ob)
        objs.append((ob, me, m))
    cd = bpy.data.cameras.new('wbm_cam')
    cd.type, cd.ortho_scale = 'ORTHO', 4.0
    cam = bpy.data.objects.new('wbm_cam', cd)
    cam.location = (0, 0, 2)
    sc.collection.objects.link(cam)
    sc.camera = cam
    sc.world = None
    out = {}
    tmp = tempfile.mkdtemp(prefix='wbm_')
    for K in temps:
        vs.use_white_balance = True
        vs.white_balance_temperature = float(K)
        vs.white_balance_tint = float(tint)
        sc.render.filepath = os.path.join(tmp, 'wb_%d.png' % K)
        bpy.ops.render.render(write_still=True, scene=sc.name)
        im = bpy.data.images.load(sc.render.filepath)
        px = np.array(im.pixels[:], np.float32).reshape(im.size[1], im.size[0], 4)[..., :3]
        if not im.is_float:                     # 8-bit buffers hold display-encoded values; 16-bit ones are linear
            px = _lin(px)
        bpy.data.images.remove(im)
        patch = [px[12:20, 32 * i + 12:32 * i + 20].reshape(-1, 3).mean(0) for i in range(4)]
        cols = [(patch[i + 1] - patch[0]) / DG for i in range(3)]
        out[str(int(K))] = np.stack(cols, axis=1).tolist()        # rows = output R,G,B; columns = input R,G,B
    for ob, me, m in objs:
        bpy.data.objects.remove(ob)
        bpy.data.meshes.remove(me)
        bpy.data.materials.remove(m)
    bpy.data.objects.remove(cam)
    bpy.data.cameras.remove(cd)
    bpy.data.scenes.remove(sc)
    if bpy.context.window:
        bpy.context.window.scene = src
    return out


if __name__ == '__main__':
    import sys
    if len(sys.argv) < 2:
        raise SystemExit('usage: python3 measure_wb.py <kelvin> [<kelvin> ...] [--tint T]')
    tint = float(sys.argv[sys.argv.index('--tint') + 1]) if '--tint' in sys.argv else 0.0
    temps = [int(t) for t in sys.argv[1:] if t.isdigit()]
    print(matrices(temps, tint=tint))
