"""VR bakes (Blender 5.3) on vr/work/vr_prep.blend.
    python3 vr_bake.py measure
    python3 vr_bake.py lm <atlas> <part> <nparts> [spp]     -> work/lm<atlas>_p<part>.exr  (lighting, no margin)
    python3 vr_bake.py lmnormal <atlas>                     -> work/lm<atlas>_normal.exr
    python3 vr_bake.py albedo                               -> work/albedo.exr
"""
import json
import os
import sys
import time

import bpy
import numpy as np

from vr_config import WORK, scene, GROUND
T0 = time.time()
args = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else sys.argv[1:]
mode = args[0]


def log(*a):
    print('[bake %5.1fs]' % (time.time() - T0), *a, flush=True)


bpy.ops.wm.open_mainfile(filepath=WORK + '/vr_prep.blend')
sc = scene(bpy)
vl = sc.view_layers[0]
meta = json.load(open(WORK + '/vr_meta.json'))
sc.render.engine = 'CYCLES'
sc.cycles.device = 'CPU'
sc.render.bake.use_selected_to_active = False


def save_exr(img, path):
    img.filepath_raw = path
    img.file_format = 'OPEN_EXR'
    if hasattr(img, 'use_half_precision'):
        img.use_half_precision = False
    img.save()


def set_bake_target(objs, img):
    mats = {s.material for o in objs for s in o.material_slots if s.material}
    for m in mats:
        nt = m.node_tree
        n = nt.nodes.get('VR_BAKE') or nt.nodes.new('ShaderNodeTexImage')
        n.name = 'VR_BAKE'
        n.image = img
        nt.nodes.active = n


def select(objs):
    for o in sc.objects:
        o.select_set(False)
    for o in objs:
        o.select_set(True)
    vl.objects.active = objs[0]


def use_uv(objs, name):
    for o in objs:
        o.data.uv_layers.active = o.data.uv_layers[name]


def simplify_materials():
    """Light transport only needs each surface's average colour and gloss, not procedural detail:
    swap every textured regular material for a plain Principled with its measured average albedo."""
    avg = json.load(open(WORK + '/measure.json')).get('avg', {})
    n = 0
    for name, d in meta['materials'].items():
        if d['cls'] != 'regular' or name not in bpy.data.materials:
            continue
        m = bpy.data.materials[name]
        if name in avg:
            base = avg[name] + [1.0]
        elif d.get('measure_albedo'):
            base = json.load(open(WORK + '/measure.json'))[name]['rgb'] + [1.0]
        else:
            continue          # untextured material: already cheap, keep it exactly
        nt = m.node_tree
        for nd in list(nt.nodes):
            nt.nodes.remove(nd)
        p = nt.nodes.new('ShaderNodeBsdfPrincipled')
        p.inputs['Base Color'].default_value = base
        p.inputs['Metallic'].default_value = d.get('metallic', 0.0)
        p.inputs['Roughness'].default_value = d.get('rough', 0.5)
        p.inputs['Sheen Weight'].default_value = d.get('sheen', 0.0)
        p.inputs['Coat Weight'].default_value = d.get('coat', 0.0)
        if d.get('opacity', 1.0) < 1.0:
            p.inputs['Alpha'].default_value = d['opacity']
        o = nt.nodes.new('ShaderNodeOutputMaterial')
        nt.links.new(p.outputs[0], o.inputs['Surface'])
        n += 1
    log('simplified %d textured materials for light transport' % n)


if mode == 'measure':
    # small bakes on a temporary plane: average albedo of procedural paints, emission of emissive materials
    out = {}
    tmp = bpy.data.scenes.new('measure')
    tmp.render.engine = 'CYCLES'
    tmp.cycles.device = 'CPU'
    tmp.cycles.samples = 16
    me = bpy.data.meshes.new('plane')
    me.from_pydata([(-1, -1, 0), (1, -1, 0), (1, 1, 0), (-1, 1, 0)], [], [(0, 1, 2, 3)])
    uv = me.uv_layers.new(name='UVMap')
    uv.data.foreach_set('uv', [0, 0, 1, 0, 1, 1, 0, 1])
    pl = bpy.data.objects.new('plane', me)
    tmp.collection.objects.link(pl)
    img = bpy.data.images.new('m', 32, 32, float_buffer=True)
    only_avg = len(args) > 1 and args[1] == 'avg'
    jobs = [] if only_avg else [(n, 'albedo') for n, d in meta['materials'].items() if d.get('measure_albedo')] + \
           [(n, 'emit') for n, d in meta['materials'].items() if d['cls'] == 'emissive']
    jobs += [(n, 'avg') for n, d in meta['materials'].items() if d['textured'] and d['cls'] == 'regular']
    if only_avg:
        out = json.load(open(WORK + '/measure.json'))
    for name, what in jobs:
        m = bpy.data.materials[name]
        me.materials.clear()
        me.materials.append(m)
        n = m.node_tree.nodes.new('ShaderNodeTexImage')
        n.image = img
        m.node_tree.nodes.active = n
        with bpy.context.temp_override(scene=tmp, view_layer=tmp.view_layers[0], active_object=pl,
                                       selected_objects=[pl], object=pl):
            if what in ('albedo', 'avg'):
                bpy.ops.object.bake(type='DIFFUSE', pass_filter={'COLOR'}, margin=0, use_clear=True)
            else:
                bpy.ops.object.bake(type='EMIT', margin=0, use_clear=True)
        a = np.array(img.pixels[:]).reshape(-1, 4)[:, :3].mean(0)
        if what == 'avg':
            out.setdefault('avg', {})[name] = [float(x) for x in a]
        else:
            out[name] = {'what': what, 'rgb': [float(x) for x in a]}
        m.node_tree.nodes.remove(n)
        log(name, what, np.round(a, 4))
    # the exterior ground: diffuse light x colour seen from above, averaged
    g = bpy.data.objects.get(GROUND) if GROUND else None
    if g and not only_avg:
        gimg = bpy.data.images.new('g', 16, 16, float_buffer=True)
        set_bake_target([g], gimg)
        if 'VRG' not in g.data.uv_layers:
            g.data.uv_layers.new(name='VRG')
        g.data.uv_layers.active = g.data.uv_layers['VRG']
        # map every face to the full square so the top face fills the image
        uvd = g.data.uv_layers['VRG'].data
        top = max(g.data.polygons, key=lambda p: (g.matrix_world @ p.center).z)
        vals = [0.0] * (len(uvd) * 2)
        for li, (u, v) in zip(top.loop_indices, [(0, 0), (1, 0), (1, 1), (0, 1)]):
            vals[2 * li], vals[2 * li + 1] = u, v
        uvd.foreach_set('uv', vals)
        select([g])
        sc.cycles.samples = 16
        bpy.ops.object.bake(type='DIFFUSE', pass_filter={'DIRECT', 'INDIRECT', 'COLOR'}, margin=0, use_clear=True)
        a = np.array(gimg.pixels[:]).reshape(-1, 4)
        a = a[a[:, 3] > 0][:, :3].mean(0)
        out['ground'] = {'what': 'radiance', 'rgb': [float(x) for x in a]}
        log('ground radiance', np.round(a, 4))
    json.dump(out, open(WORK + '/measure.json', 'w'), indent=1)

elif mode == 'lm':
    g, part, nparts = int(args[1]), int(args[2]), int(args[3])
    spp = int(args[4]) if len(args) > 4 else 32
    names = meta['lm_groups'][g]['objects']
    objs = [bpy.data.objects[n] for n in names]
    objs = objs[part::nparts]
    S = meta['lm_atlas']
    simplify_materials()
    img = bpy.data.images.new('LM%d' % g, S, S, float_buffer=True, alpha=True)
    set_bake_target(objs, img)
    use_uv(objs, 'LM')
    select(objs)
    sc.cycles.samples = spp
    log('baking lightmap %d part %d/%d: %d objects, %d spp' % (g, part + 1, nparts, len(objs), spp))
    bpy.ops.object.bake(type='DIFFUSE', pass_filter={'DIRECT', 'INDIRECT'}, margin=0, use_clear=True)
    save_exr(img, WORK + '/lm%d_p%d.exr' % (g, part))
    a = np.array(img.pixels[:]).reshape(S, S, 4)
    log('done: %.2fM texels, mean %.3f, max %.2f' % ((a[..., 3] > 0).sum() / 1e6, a[..., :3][a[..., 3] > 0].mean(),
                                                    a[..., :3].max()))

elif mode == 'lmsub':
    # re-bake only the faces whose lightmap is still noisy after denoising, at a higher sample count.
    # Clean faces are pointed at a tiny dummy image so Cycles spends no samples on them; they still
    # take part in light transport exactly as before.
    g, spp, thr = int(args[1]), int(args[2]), float(args[3])
    o = bpy.data.objects[meta['lm_groups'][g]['objects'][0]]
    S = meta['lm_atlas']
    simplify_materials()
    nu = np.load(WORK + '/lm%d_nu.npy' % g)
    me = o.data
    nl = len(me.loops); npoly = len(me.polygons)
    uv = np.zeros(nl * 2, np.float32); me.uv_layers['LM'].data.foreach_get('uv', uv); uv = uv.reshape(-1, 2)
    ls = np.zeros(npoly, np.int32); lt = np.zeros(npoly, np.int32)
    me.polygons.foreach_get('loop_start', ls); me.polygons.foreach_get('loop_total', lt)
    cen = np.add.reduceat(uv, ls) / lt[:, None]
    def samp(p):
        c = np.clip((p[:, 0] * S).astype(int), 0, S - 1); r = np.clip((p[:, 1] * S).astype(int), 0, S - 1)
        return nu[r, c]
    score = samp(cen)
    loop_face = np.repeat(np.arange(npoly), lt)
    inner = uv * 0.75 + cen[loop_face] * 0.25
    np.maximum.at(score, loop_face, samp(inner))
    area = np.zeros(npoly, np.float32)
    # UV area per face (shoelace over loops) -> texel-weighted fraction
    nxt = np.arange(nl) + 1; ends = ls + lt; nxt[ends - 1] = ls
    cross = uv[:, 0] * uv[nxt, 1] - uv[nxt, 0] * uv[:, 1]
    area = np.abs(np.add.reduceat(cross, ls)) * 0.5
    noisy = score > thr
    log('atlas %d: %d/%d faces noisy (thr %.2f), %.1f%% of lightmap area' % (g, noisy.sum(), npoly, thr, 100 * area[noisy].sum() / area.sum()))
    img = bpy.data.images.new('LMS%d' % g, S, S, float_buffer=True, alpha=True)
    img.generated_color = (0, 0, 0, 0)
    dummy = bpy.data.images.new('LMdummy', 4, 4, float_buffer=True, alpha=True)
    set_bake_target([o], img)
    nslots = len(o.material_slots)
    for k in range(nslots):
        m = o.material_slots[k].material
        mc = m.copy(); mc.name = m.name + '__clean'
        mc.node_tree.nodes['VR_BAKE'].image = dummy
        mc.node_tree.nodes.active = mc.node_tree.nodes['VR_BAKE']
        o.data.materials.append(mc)
    mi = np.zeros(npoly, np.int32); me.polygons.foreach_get('material_index', mi)
    mi = np.where(noisy, mi, mi + nslots).astype(np.int32); me.polygons.foreach_set('material_index', mi); me.update()
    use_uv([o], 'LM')
    select([o])
    sc.cycles.samples = spp
    log('baking %d spp on the noisy faces' % spp)
    bpy.ops.object.bake(type='DIFFUSE', pass_filter={'DIRECT', 'INDIRECT'}, margin=0, use_clear=True)
    save_exr(img, WORK + '/lm%d_sub.exr' % g)
    a = np.array(img.pixels[:]).reshape(S, S, 4)
    log('done: %.2fM texels re-baked, mean %.3f' % ((a[..., 3] > 0).sum() / 1e6, a[..., :3][a[..., 3] > 0].mean()))

elif mode == 'lmnormal':
    g = int(args[1])
    objs = [bpy.data.objects[n] for n in meta['lm_groups'][g]['objects']]
    S = meta['lm_atlas']
    simplify_materials()          # geometric normals (no procedural bump) are what the denoiser wants
    img = bpy.data.images.new('N%d' % g, S, S, float_buffer=True, alpha=True)
    set_bake_target(objs, img)
    use_uv(objs, 'LM')
    select(objs)
    sc.cycles.samples = 1
    bpy.ops.object.bake(type='NORMAL', normal_space='OBJECT', margin=0, use_clear=True)
    save_exr(img, WORK + '/lm%d_normal.exr' % g)
    log('normal bake done')

elif mode == 'albedo':
    S = int(args[1]) if len(args) > 1 else meta['al_atlas']
    only = args[2] if len(args) > 2 else None
    objs = [bpy.data.objects[n] for n in meta['tex_objects'] if only in (None, n)]
    img = bpy.data.images.new('AL', S, S, float_buffer=True, alpha=True)
    img.generated_color = (0, 0, 0, 0)       # unbaked texels keep alpha 0 -> coverage mask
    set_bake_target(objs, img)
    use_uv(objs, 'AL')
    select(objs)
    # colour only: no lights, no bounces, black world -> just shader evaluation
    for o in sc.objects:
        if o.type == 'LIGHT':
            o.hide_render = True
    w = bpy.data.worlds.new('black')
    w.color = (0, 0, 0)
    sc.world = w
    c = sc.cycles
    c.max_bounces = c.diffuse_bounces = c.glossy_bounces = c.transmission_bounces = c.volume_bounces = 0
    c.transparent_max_bounces = 0
    if hasattr(c, 'use_light_tree'):
        c.use_light_tree = False
    sc.cycles.samples = 2
    # colour pass does not need bump or displacement: cut those links so procedural heights are not evaluated
    for m in {s.material for o in objs for s in o.material_slots if s.material}:
        nt = m.node_tree
        for l in list(nt.links):
            if l.to_socket.identifier in ('Normal', 'Coat Normal', 'Clearcoat Normal', 'Displacement'):
                nt.links.remove(l)
    log('baking albedo: %d objects' % len(objs))
    bpy.ops.object.bake(type='DIFFUSE', pass_filter={'COLOR'}, margin=0, use_clear=True)
    save_exr(img, WORK + '/albedo%s.exr' % ('_' + only if only else ''))
    a = np.array(img.pixels[:]).reshape(S, S, 4)
    log('albedo done: %.1fM texels' % ((a[..., 3] > 0).sum() / 1e6))
