"""Export a .blend made in Blender 4.x/5.x to a version-independent data file that rebuild_portable.py rebuilds
natively inside older Blender versions (3.x and up). Use it when the user's Blender cannot open the file.

    python3 export_portable.py <Project_vNN.blend> <Project_vNN_data.bin> [render_animation.py]

Covers meshes (with UVs, custom normals), procedural node materials (Principled v2 -> v1 mapping happens on
import), lights (temperature baked into colour), cameras (DoF, shift), light probes, modifiers, collections,
instances, scenes, markers, camera animation (slotted or legacy actions), texts, packed images and the
colour-management look (white balance emulated in the compositor where the old version lacks it).
"""
import array
import json
import math
import sys
import zipfile

import bpy
from bpy_extras.anim_utils import action_get_channelbag_for_slot

_a = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else sys.argv[1:]
SRC, OUT = _a[0], _a[1]
RENDER_SCRIPT = _a[2] if len(_a) > 2 else None
bpy.ops.wm.open_mainfile(filepath=SRC)

# Measured in Blender 5.3 (sun light on a white diffuse plane, EXR, ratio to a 6500K-off light):
# the RGB multiplier that Light.use_temperature applies on top of Light.color. The three temperatures are
# مثال من مشروع الشقة (the ones its lights used); any other temperature uses the Planckian formula in temp_rgb().
TEMP_RGB = {2700: (1.93508, 0.80353, 0.19172),
            3000: (1.77084, 0.84429, 0.27222),
            5400: (1.15654, 0.96954, 0.84313)}


def temp_rgb(t):
    """RGB multiplier of a light's colour temperature (luminance 1): measured values when we have them, otherwise
    the Planckian locus (Kim et al. cubic fit, 1667-25000 K) converted to linear Rec.709 (within ~0.5% of Blender)."""
    t = int(round(t))
    if t in TEMP_RGB:
        return TEMP_RGB[t]
    T = min(max(float(t), 1667.0), 25000.0)
    if T <= 4000:
        x = -0.2661239e9 / T ** 3 - 0.2343589e6 / T ** 2 + 0.8776956e3 / T + 0.179910
    else:
        x = -3.0258469e9 / T ** 3 + 2.1070379e6 / T ** 2 + 0.2226347e3 / T + 0.240390
    if T <= 2222:
        y = -1.1063814 * x ** 3 - 1.34811020 * x ** 2 + 2.18555832 * x - 0.20219683
    elif T <= 4000:
        y = -0.9549476 * x ** 3 - 1.37418593 * x ** 2 + 2.09137015 * x - 0.16748867
    else:
        y = 3.0817580 * x ** 3 - 5.87338670 * x ** 2 + 3.75112997 * x - 0.37001483
    X, Y, Z = x / y, 1.0, (1 - x - y) / y
    return (3.2406 * X - 1.5372 * Y - 0.4986 * Z, -0.9689 * X + 1.8758 * Y + 0.0415 * Z, 0.0557 * X - 0.2040 * Y + 1.0570 * Z)
# Measured in Blender 5.3 (emission patches, Standard view, 16-bit PNG, linearised): the 3x3 linear
# Rec.709 matrix that the view white balance applies (columns = response to +R, +G, +B; checked
# against grey). Used to emulate white balance in Blender versions that have none (before 4.3).
# The two entries are مثال من مشروع الشقة (its two looks); any other temperature/tint the file uses is measured
# on export with ../vr/measure_wb.py (_wb_needed below).
WB_MATRIX = {
    '4250|3.0': [[0.8888221599371382, -0.18725396766212363, -0.03200147896505107],
                 [0.008978867889703201, 1.0583148603217112, -0.011471358064906179],
                 [0.014651551936254448, 0.05236804498771119, 1.6001588218980989]],
    '3600|3.0': [[0.8396986193416345, -0.28184885834850776, -0.05532585574084259],
                 [0.013271865746783407, 1.0941274734490376, -0.02116585049186409],
                 [0.02594841373807777, 0.0951383419107682, 2.0933983586622453]]}

ID_COLL = [(bpy.types.Object, 'objects'), (bpy.types.Image, 'images'), (bpy.types.Texture, 'textures'),
           (bpy.types.Material, 'materials'), (bpy.types.Camera, 'cameras'), (bpy.types.Light, 'lights'),
           (bpy.types.Collection, 'collections'), (bpy.types.World, 'worlds'), (bpy.types.Mesh, 'meshes'),
           (bpy.types.Scene, 'scenes'), (bpy.types.LightProbe, 'lightprobes'), (bpy.types.Text, 'texts')]


def id_ref(v):
    for cls, coll in ID_COLL:
        if isinstance(v, cls):
            return {'__id__': coll, 'name': v.name}
    return None


def plain(v):
    if v is None or isinstance(v, (bool, int, float, str)):
        return v
    try:
        return [plain(x) for x in v]
    except TypeError:
        return None


def rna_dump(st, base=None, skip=()):
    """Writable RNA properties of st that are not defined on base."""
    base_keys = set(base.bl_rna.properties.keys()) if base else set()
    out = {}
    for p in st.bl_rna.properties:
        k = p.identifier
        if k == 'rna_type' or k in base_keys or k in skip:
            continue
        if p.type == 'COLLECTION':
            continue
        try:
            v = getattr(st, k)
        except Exception:
            continue
        if p.type == 'POINTER':
            if p.is_readonly or v is None:
                continue
            r = id_ref(v)
            if r:
                out[k] = r
            continue
        if p.is_readonly:
            continue
        if p.type == 'ENUM' and p.is_enum_flag:
            out[k] = {'__set__': sorted(v)}
            continue
        pv = plain(v)
        if pv is not None:
            out[k] = pv
    return out


def pick(st, keys):
    out = {}
    for k in keys:
        if hasattr(st, k):
            v = getattr(st, k)
            r = id_ref(v) if v is not None and not isinstance(v, (bool, int, float, str)) else None
            out[k] = r if r else plain(v)
    return out


NODE_BASE = bpy.types.ShaderNode


def dump_nodetree(nt):
    nodes, links = [], []
    for n in nt.nodes:
        nd = {'name': n.name, 'idname': n.bl_idname, 'label': n.label,
              'location': [n.location[0], n.location[1]], 'width': n.width,
              'hide': n.hide, 'mute': n.mute, 'props': rna_dump(n, NODE_BASE), 'inputs': []}
        if getattr(n, 'color_ramp', None) is not None:
            cr = n.color_ramp
            nd['color_ramp'] = {'color_mode': cr.color_mode, 'interpolation': cr.interpolation,
                                'hue_interpolation': cr.hue_interpolation,
                                'elements': [[e.position, list(e.color)] for e in cr.elements]}
        for s in n.inputs:
            sd = {'id': s.identifier, 'name': s.name, 'type': s.type, 'hide': s.hide}
            if hasattr(s, 'default_value'):
                sd['value'] = plain(s.default_value)
            nd['inputs'].append(sd)
        nodes.append(nd)
    for l in nt.links:
        if not l.is_valid:
            continue
        links.append({'from_node': l.from_node.name, 'from_socket': l.from_socket.identifier,
                      'to_node': l.to_node.name, 'to_socket': l.to_socket.identifier,
                      'muted': l.is_muted})
    return {'nodes': nodes, 'links': links}


# white balance matrices for every (temperature, tint) the scenes use (view settings, their keys, camera props):
# measured in this Blender with ../vr/measure_wb.py when not already known (needs Blender 4.3+).
def _wb_needed():
    need = set()
    for sc_ in bpy.data.scenes:
        vs_ = sc_.view_settings
        if not getattr(vs_, 'use_white_balance', False):
            continue
        tint = round(float(getattr(vs_, 'white_balance_tint', 0.0)), 1)
        need.add((int(round(vs_.white_balance_temperature)), tint))
        ad = sc_.animation_data
        act = ad.action if ad else None
        if act is not None:
            fcs = []
            try:
                fcs = list(act.fcurves)
            except Exception:
                for layer in getattr(act, 'layers', []):
                    for strip in layer.strips:
                        for bag in getattr(strip, 'channelbags', []):
                            fcs += list(bag.fcurves)
            for fc in fcs:
                if fc.data_path.endswith('white_balance_temperature'):
                    need |= {(int(round(k.co.y)), tint) for k in fc.keyframe_points}
        for o in sc_.objects:
            if o.type == 'CAMERA' and 'white_balance' in o:
                need.add((int(round(float(o['white_balance']))), tint))
    return need


_missing = sorted(k for k in _wb_needed() if '%d|%.1f' % k not in WB_MATRIX)
if _missing:
    import os as _os2
    sys.path.insert(0, _os2.path.join(_os2.path.dirname(_os2.path.abspath(__file__)), '..', 'vr'))
    try:
        import measure_wb
        for _tint in sorted({t for _, t in _missing}):
            for _k, _m in measure_wb.matrices([k for k, t in _missing if t == _tint], _tint).items():
                WB_MATRIX['%s|%.1f' % (_k, _tint)] = _m
        print('measured white balance matrices:', ['%d|%.1f' % k for k in _missing])
    except Exception as _e:
        print('! could not measure white balance %s (%s); old Blender will use the nearest one' % (_missing, _e))

Z = zipfile.ZipFile(OUT, 'w', zipfile.ZIP_DEFLATED, compresslevel=6)
import os as _os
D = {'format': 1, 'source': '%s (Blender %s)' % (_os.path.basename(SRC), bpy.app.version_string),
     'project': _os.path.splitext(_os.path.basename(SRC))[0],
     'wb_matrix': WB_MATRIX}

# ---------------------------------------------------------------- images, textures
D['images'] = []
for im in bpy.data.images:
    if im.source != 'FILE' or not im.packed_file:
        continue
    fname = im.name if im.name.lower().endswith('.png') else im.name + '.png'
    Z.writestr('images/' + fname, bytes(im.packed_file.data))
    D['images'].append({'name': im.name, 'file': fname, 'colorspace': im.colorspace_settings.name,
                        'alpha_mode': im.alpha_mode})
D['textures'] = [{'name': t.name, 'type': t.type, 'props': rna_dump(t, bpy.types.ID, skip={'type'})}
                 for t in bpy.data.textures]

# ---------------------------------------------------------------- materials, worlds
MAT_KEYS = ['diffuse_color', 'metallic', 'roughness', 'specular_intensity', 'blend_method',
            'use_backface_culling', 'show_transparent_back', 'alpha_threshold', 'pass_index',
            'use_screen_refraction', 'refraction_depth', 'use_sss_translucency']
D['materials'] = []
for m in bpy.data.materials:
    md = {'name': m.name, 'settings': pick(m, MAT_KEYS),
          'displacement_method': getattr(m, 'displacement_method', 'BUMP')}
    if m.node_tree:
        md['tree'] = dump_nodetree(m.node_tree)
    D['materials'].append(md)
D['worlds'] = [{'name': w.name, 'color': list(w.color), 'tree': dump_nodetree(w.node_tree) if w.node_tree else None}
               for w in bpy.data.worlds]

# ---------------------------------------------------------------- meshes
needs_autosmooth = set()
for o in bpy.data.objects:
    if o.type != 'MESH':
        continue
    for md in o.modifiers:
        if (md.type == 'BEVEL' and md.harden_normals) or (md.type == 'SUBSURF' and md.use_custom_normals):
            needs_autosmooth.add(o.data.name)
D['meshes'] = []
for i, me in enumerate(bpy.data.meshes):
    p = 'mesh/%d/' % i
    nv, nf, nl = len(me.vertices), len(me.polygons), len(me.loops)
    co = array.array('f', [0.0]) * (nv * 3)
    me.vertices.foreach_get('co', co)
    ls = array.array('i', [0]) * nf
    lt = array.array('i', [0]) * nf
    me.polygons.foreach_get('loop_start', ls)
    me.polygons.foreach_get('loop_total', lt)
    vi = array.array('i', [0]) * nl
    me.loops.foreach_get('vertex_index', vi)
    # loops in polygon order (normally already contiguous)
    order = None
    if any(ls[k] != (ls[k - 1] + lt[k - 1] if k else 0) for k in range(nf)):
        order = [j for k in range(nf) for j in range(ls[k], ls[k] + lt[k])]
        vi = array.array('i', [vi[j] for j in order])
    Z.writestr(p + 'co', co.tobytes())
    Z.writestr(p + 'loops', vi.tobytes())
    Z.writestr(p + 'fsize', lt.tobytes())
    sm = array.array('b', [0]) * nf
    me.polygons.foreach_get('use_smooth', sm)
    Z.writestr(p + 'smooth', sm.tobytes())
    mi = array.array('i', [0]) * nf
    me.polygons.foreach_get('material_index', mi)
    has_mi = any(mi)
    if has_mi:
        Z.writestr(p + 'mat', mi.tobytes())
    uvs = []
    for j, uv in enumerate(me.uv_layers):
        a = array.array('f', [0.0]) * (nl * 2)
        uv.uv.foreach_get('vector', a)
        if order:
            a = array.array('f', [a[2 * q + c] for q in order for c in (0, 1)])
        Z.writestr(p + 'uv%d' % j, a.tobytes())
        uvs.append({'name': uv.name, 'active': uv.active, 'active_render': uv.active_render})
    has_cn = me.has_custom_normals
    if has_cn:
        a = array.array('f', [0.0]) * (nl * 3)
        me.corner_normals.foreach_get('vector', a)
        if order:
            a = array.array('f', [a[3 * q + c] for q in order for c in (0, 1, 2)])
        Z.writestr(p + 'cnor', a.tobytes())
    sharp = []
    if 'sharp_edge' in me.attributes:
        for e in me.edges:
            if e.use_edge_sharp:
                sharp += [e.vertices[0], e.vertices[1]]
        if sharp:
            Z.writestr(p + 'sharp', array.array('i', sharp).tobytes())
    D['meshes'].append({'i': i, 'name': me.name, 'nv': nv, 'nf': nf, 'nl': nl, 'uvs': uvs,
                        'materials': [m.name if m else None for m in me.materials],
                        'has_mat_index': has_mi, 'custom_normals': has_cn, 'sharp': bool(sharp),
                        'autosmooth': me.name in needs_autosmooth or has_cn or bool(sharp)})

# ---------------------------------------------------------------- lights, cameras, probes
D['lights'] = []
for l in bpy.data.lights:
    c = list(l.color)
    if getattr(l, 'use_temperature', False):
        t = int(round(l.temperature))
        c = [c[k] * temp_rgb(t)[k] for k in range(3)]
    D['lights'].append({'name': l.name, 'type': l.type, 'props': rna_dump(l, bpy.types.ID),
                        'color_effective': c, 'energy_effective': l.energy * 2.0 ** getattr(l, 'exposure', 0.0)})
D['cameras'] = [{'name': c.name, 'props': rna_dump(c, bpy.types.ID), 'dof': rna_dump(c.dof)}
                for c in bpy.data.cameras]
D['probes'] = [{'name': p.name, 'type': p.type, 'props': rna_dump(p, bpy.types.ID, skip={'type'})}
               for p in bpy.data.lightprobes]

# ---------------------------------------------------------------- objects
OBJ_KEYS = ['hide_render', 'hide_viewport', 'hide_select', 'visible_camera', 'visible_diffuse',
            'visible_glossy', 'visible_transmission', 'visible_volume_scatter', 'visible_shadow',
            'is_shadow_catcher', 'is_holdout', 'display_type', 'show_in_front', 'show_wire', 'show_name',
            'color', 'empty_display_type', 'empty_display_size', 'rotation_mode', 'location',
            'rotation_euler', 'rotation_quaternion', 'rotation_axis_angle', 'scale', 'delta_location',
            'delta_rotation_euler', 'delta_scale', 'parent_type', 'pass_index']
MOD_SHOW = ['show_viewport', 'show_render', 'show_in_editmode', 'show_on_cage']
D['objects'] = []
for o in bpy.data.objects:
    od = {'name': o.name, 'type': o.type, 'data': o.data.name if o.data else None,
          'parent': o.parent.name if o.parent else None,
          'matrix_parent_inverse': [list(r) for r in o.matrix_parent_inverse],
          'props': pick(o, OBJ_KEYS),
          'modifiers': [{'name': md.name, 'type': md.type, 'show': pick(md, MOD_SHOW),
                         'props': rna_dump(md, bpy.types.Modifier)} for md in o.modifiers],
          'custom': {k: plain(o[k]) for k in o.keys() if isinstance(plain(o[k]), (int, float, str, list))}}
    if o.vertex_groups:
        vgs = []
        for vg in o.vertex_groups:
            idx, w = [], []
            for v in o.data.vertices:
                for g in v.groups:
                    if g.group == vg.index:
                        idx.append(v.index)
                        w.append(g.weight)
            vgs.append({'name': vg.name, 'lock': vg.lock_weight, 'idx': idx, 'w': w})
        od['vertex_groups'] = vgs
    D['objects'].append(od)

# ---------------------------------------------------------------- collections, scenes
D['collections'] = [{'name': c.name, 'children': [ch.name for ch in c.children],
                     'objects': [o.name for o in c.objects], 'hide_render': c.hide_render,
                     'hide_viewport': c.hide_viewport, 'hide_select': c.hide_select}
                    for c in bpy.data.collections]

RENDER_KEYS = ['engine', 'resolution_x', 'resolution_y', 'resolution_percentage', 'pixel_aspect_x',
               'pixel_aspect_y', 'fps', 'fps_base', 'use_motion_blur', 'motion_blur_shutter',
               'motion_blur_position', 'film_transparent', 'filepath', 'use_file_extension', 'use_overwrite',
               'use_placeholder', 'use_persistent_data', 'dither_intensity', 'filter_size',
               'use_compositing', 'use_sequencer', 'use_border', 'use_crop_to_border', 'use_simplify',
               'simplify_subdivision', 'simplify_subdivision_render', 'use_high_quality_normals']
IMAGE_KEYS = ['file_format', 'color_mode', 'color_depth', 'compression', 'quality']
CYCLES_KEYS = ['samples', 'preview_samples', 'use_adaptive_sampling', 'adaptive_threshold',
               'adaptive_min_samples', 'use_preview_adaptive_sampling', 'preview_adaptive_threshold',
               'time_limit', 'use_denoising', 'denoiser', 'use_preview_denoising', 'denoising_input_passes',
               'denoising_prefilter', 'max_bounces', 'diffuse_bounces', 'glossy_bounces',
               'transmission_bounces', 'volume_bounces', 'transparent_max_bounces', 'sample_clamp_direct',
               'sample_clamp_indirect', 'blur_glossy', 'caustics_reflective', 'caustics_refractive',
               'use_light_tree', 'light_sampling_threshold', 'seed', 'use_animated_seed', 'film_exposure',
               'pixel_filter_type', 'filter_width', 'use_auto_tile', 'tile_size']
EEVEE_KEYS = ['taa_render_samples', 'taa_samples', 'use_gtao', 'gtao_distance', 'use_bloom',
              'use_shadows', 'use_raytracing', 'use_volumetric_shadows', 'volumetric_tile_size',
              'volumetric_samples', 'use_fast_gi', 'fast_gi_method', 'ray_tracing_method']
VIEW_KEYS = ['view_transform', 'look', 'exposure', 'gamma', 'use_curve_mapping', 'use_white_balance',
             'white_balance_temperature', 'white_balance_tint']


def layer_flags(lc, out):
    out[lc.name] = {'exclude': lc.exclude, 'hide_viewport': lc.hide_viewport,
                    'holdout': lc.holdout, 'indirect_only': lc.indirect_only}
    for ch in lc.children:
        layer_flags(ch, out)
    return out


D['scenes'] = []
for s in bpy.data.scenes:
    sd = {'name': s.name, 'children': [c.name for c in s.collection.children],
          'objects': [o.name for o in s.collection.objects],
          'camera': s.camera.name if s.camera else None, 'world': s.world.name if s.world else None,
          'frame_start': s.frame_start, 'frame_end': s.frame_end, 'frame_step': s.frame_step,
          'render': pick(s.render, RENDER_KEYS), 'image': pick(s.render.image_settings, IMAGE_KEYS),
          'cycles': pick(s.cycles, CYCLES_KEYS), 'eevee': pick(s.eevee, EEVEE_KEYS),
          'view': pick(s.view_settings, VIEW_KEYS), 'display_device': s.display_settings.display_device,
          'markers': [{'name': m.name, 'frame': m.frame, 'camera': m.camera.name if m.camera else None}
                      for m in s.timeline_markers],
          'view_layers': []}
    for vl in s.view_layers:
        sd['view_layers'].append({'name': vl.name, 'use': vl.use,
                                  'collections': layer_flags(vl.layer_collection, {}),
                                  'hidden_objects': [o.name for o in s.objects if o.hide_get(view_layer=vl)]})
    D['scenes'].append(sd)

# ---------------------------------------------------------------- animation
D['animations'] = []


def export_anim(idb, coll):
    ad = getattr(idb, 'animation_data', None)
    if not ad or not ad.action:
        return
    assert not ad.drivers and not ad.nla_tracks, idb.name
    cb = action_get_channelbag_for_slot(ad.action, ad.action_slot)
    if cb is None:
        return
    fcs = []
    for fc in cb.fcurves:
        assert len(fc.modifiers) == 0, (idb.name, fc.data_path)
        keys = [[k.co[0], k.co[1], k.handle_left[0], k.handle_left[1], k.handle_right[0], k.handle_right[1],
                 k.handle_left_type, k.handle_right_type, k.interpolation, k.easing]
                for k in fc.keyframe_points]
        fcs.append({'path': fc.data_path, 'index': fc.array_index, 'extrapolation': fc.extrapolation,
                    'group': fc.group.name if fc.group else '', 'keys': keys})
    D['animations'].append({'coll': coll, 'name': idb.name, 'action': ad.action.name, 'fcurves': fcs})


for coll in ('objects', 'cameras', 'lights', 'scenes', 'materials', 'worlds', 'meshes'):
    for idb in getattr(bpy.data, coll):
        export_anim(idb, coll)

# ---------------------------------------------------------------- texts
D['texts'] = []
for t in bpy.data.texts:
    fname = t.name if '.' in t.name else t.name + '.txt'
    content = t.as_string()
    if t.name == 'render_animation.py':
        content = open(RENDER_SCRIPT, encoding='utf-8').read() if RENDER_SCRIPT else t.as_string()
    Z.writestr('texts/' + fname, content.encode('utf-8'))
    D['texts'].append({'name': t.name, 'file': fname})

# ---------------------------------------------------------------- reference samples for verification
_sc0 = bpy.context.scene
FRAMES = sorted({int(round(_sc0.frame_start + i * (_sc0.frame_end - _sc0.frame_start) / 11.0)) for i in range(12)})
ref = {'frames': FRAMES, 'objects': {}, 'cam_shift': {}, 'exposure': {}}
for s in bpy.data.scenes:
    ref['exposure'][s.name] = []
sc = bpy.context.scene
for f in FRAMES:
    sc.frame_set(f)
    for o in sc.objects:
        ref['objects'].setdefault(o.name, []).append([x for r in o.matrix_world for x in r])
    for o in sc.objects:
        if o.type == 'CAMERA':
            ref['cam_shift'].setdefault(o.name, []).append([o.data.shift_x, o.data.shift_y, o.data.lens])
    ref['exposure'][sc.name].append(sc.view_settings.exposure)
Z.writestr('verify.json', json.dumps(ref))

name_max = max(len(x.name.encode()) for coll in (bpy.data.objects, bpy.data.meshes, bpy.data.materials,
                                                  bpy.data.collections, bpy.data.lights, bpy.data.cameras)
               for x in coll)
assert name_max <= 63, 'names longer than 63 bytes break Blender 3.x'
Z.writestr('scene.json', json.dumps(D))
Z.close()
print('EXPORTED', OUT, 'meshes', len(D['meshes']), 'objects', len(D['objects']), 'materials',
      len(D['materials']), 'anims', len(D['animations']), 'longest name', name_max)
