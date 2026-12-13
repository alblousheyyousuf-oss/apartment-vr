"""Rebuild a scene for older Blender versions (written for Blender 3.4, works up to 5.x).

Blender 3.x cannot open .blend files saved by Blender 4.0 or newer. This script rebuilds the whole scene
natively inside the Blender you run it in, from the <Project>_data.bin made by export_portable.py, then
saves <Project>_Blender<version>.blend in the same folder. Open that file from then on.

How to run (e.g. Blender 3.4):
  1. Keep this script and the _data.bin file in the same folder.
  2. Blender -> Scripting tab -> Text > Open -> choose this file.
  3. Text > Run Script (Alt+P). Blender freezes for one to three minutes while it builds.
  4. When the message appears, the new .blend is saved next to this script.
The script starts from a clean file: anything in the open scene (the default cube) is removed.
"""
import array
import glob
import json
import math
import os
import sys
import tempfile
import time
import zipfile

import bpy
from mathutils import Matrix

DATA_NAME = None          # any *_data*.bin next to this script (or pass the path after --)
V = bpy.app.version
LOG = []
DEFERRED = []
T0 = time.time()


def log(msg):
    print('[rebuild %5.1fs] %s' % (time.time() - T0, msg), flush=True)


def warn(msg):
    LOG.append(msg)
    print('[rebuild] ! ' + msg, flush=True)


# ------------------------------------------------------------------------------------ data file
def candidate_dirs():
    dirs = []
    try:
        sd = bpy.context.space_data
        if sd and sd.type == 'TEXT_EDITOR' and sd.text and sd.text.filepath:
            dirs.append(os.path.dirname(bpy.path.abspath(sd.text.filepath)))
    except Exception:
        pass
    for t in bpy.data.texts:
        if t.filepath and 'rebuild_portable' in os.path.basename(t.filepath):
            dirs.append(os.path.dirname(bpy.path.abspath(t.filepath)))
    f = globals().get('__file__')
    if f and os.path.isabs(f):
        dirs.append(os.path.dirname(f))
    if bpy.data.filepath:
        dirs.append(os.path.dirname(bpy.data.filepath))
    home = os.path.expanduser('~')
    dirs += [os.path.join(home, d) for d in ('Downloads', 'Desktop', 'Documents')] + [home]
    return dirs


def find_data():
    args = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
    for a in args:
        if a.endswith('.bin') and os.path.isfile(a):
            return a
    for d in candidate_dirs():
        if not d or not os.path.isdir(d):
            continue
        if DATA_NAME and os.path.isfile(os.path.join(d, DATA_NAME)):
            return os.path.join(d, DATA_NAME)
        hits = sorted(glob.glob(os.path.join(d, '*_data*.bin')) + glob.glob(os.path.join(d, '*', '*_data*.bin')))
        if hits:
            return hits[0]
    raise RuntimeError('*_data.bin not found. Put it in the same folder as this script, '
                       'then open the script with Text > Open and run it again.')


DATA_PATH = find_data()
Z = zipfile.ZipFile(DATA_PATH)
D = json.loads(Z.read('scene.json').decode('utf-8'))
OUT_NAME = '%s_Blender%d.%d.blend' % (D.get('project', 'Rebuilt'), V[0], V[1])


def blob(name, tc):
    a = array.array(tc)
    a.frombytes(Z.read(name))
    return a


# ------------------------------------------------------------------------------------ helpers
def resolve(v):
    coll = getattr(bpy.data, v['__id__'], None)
    return coll.get(v['name']) if coll is not None else None


def set_props(target, props, owner='', skip=(), rename=None):
    rna = target.bl_rna.properties
    for k, v in props.items():
        if k in skip or v is None:
            continue
        if rename and k in rename:
            k = rename[k]
        if k not in rna or rna[k].is_readonly:
            continue
        if isinstance(v, dict):
            if '__id__' in v:
                r = resolve(v)
                if r is None:
                    DEFERRED.append((target, k, v, owner))
                    continue
                v = r
            elif '__set__' in v:
                v = set(v['__set__'])
        try:
            setattr(target, k, v)
        except Exception as e:
            warn('%s.%s = %r: %s' % (owner, k, v, e))


def progress(x):
    try:
        bpy.context.window_manager.progress_update(x)
    except Exception:
        pass


def walk_layers(lc):
    if lc is None:
        return
    yield lc
    for ch in lc.children:
        yield from walk_layers(ch)


def enum_ids(struct_type, prop):
    return [e.identifier for e in struct_type.bl_rna.properties[prop].enum_items]


# ------------------------------------------------------------------------------------ 1. clean file
def clean_file():
    keep = bpy.context.scene if bpy.context.scene else bpy.data.scenes[0]
    for sc in list(bpy.data.scenes):
        if sc != keep:
            bpy.data.scenes.remove(sc)
    for name in ('objects', 'meshes', 'materials', 'lights', 'cameras', 'lightprobes', 'collections',
                 'worlds', 'textures', 'actions', 'node_groups', 'curves', 'images'):
        coll = getattr(bpy.data, name)
        for idb in list(coll):
            if name == 'images' and idb.type in ('RENDER_RESULT', 'COMPOSITING'):
                continue
            try:
                coll.remove(idb)
            except Exception as e:
                warn('could not remove %s %s: %s' % (name, idb.name, e))
    keep.animation_data_clear()
    keep.timeline_markers.clear()
    return keep


# ------------------------------------------------------------------------------------ node trees
PRINCIPLED_V2_TO_V1 = {'Emission Color': 'Emission', 'Specular IOR Level': 'Specular', 'Coat Weight': 'Clearcoat',
                       'Coat Roughness': 'Clearcoat Roughness', 'Coat Normal': 'Clearcoat Normal',
                       'Sheen Weight': 'Sheen', 'Transmission Weight': 'Transmission',
                       'Subsurface Weight': 'Subsurface'}
MIX_TO_MIXRGB_IN = {'Factor_Float': 'Fac', 'A_Color': 'Color1', 'B_Color': 'Color2'}
MIX_TO_MIXRGB_OUT = {'Result_Color': 'Color'}


def sock(coll, ident):
    for s in coll:
        if s.identifier == ident:
            return s
    return None


def find_input(node, ident, fallback):
    s = sock(node.inputs, ident)
    if s is not None:
        if node.bl_idname == 'ShaderNodeBsdfPrincipled' and ident in ('Specular Tint', 'Sheen Tint') \
                and s.type == 'VALUE':
            return None  # v1 float tint: handled in principled_v1()
        return s
    if node.bl_idname == 'ShaderNodeBsdfPrincipled' and ident in PRINCIPLED_V2_TO_V1:
        return sock(node.inputs, PRINCIPLED_V2_TO_V1[ident])
    if fallback == 'mixrgb':
        return sock(node.inputs, MIX_TO_MIXRGB_IN.get(ident, ident))
    return None


def find_output(node, ident, fallback):
    s = sock(node.outputs, ident)
    if s is None and fallback == 'mixrgb':
        s = sock(node.outputs, MIX_TO_MIXRGB_OUT.get(ident, ident))
    return s


def set_value(s, v, owner):
    if not hasattr(s, 'default_value') or v is None:
        return
    try:
        s.default_value = v
    except Exception:
        try:
            n = len(s.default_value)
            s.default_value = (list(v) + [1.0] * 4)[:n]
        except Exception as e:
            warn('%s input %s: %s' % (owner, s.identifier, e))


def principled_v1(node, vals, owner):
    """Blender 3.x Principled BSDF: translate the 4.x/5.x inputs that changed meaning."""
    def g(k, d):
        sd = vals.get(k)
        return sd['value'] if sd and sd.get('value') is not None else d

    def put(k, v):
        s = sock(node.inputs, k)
        if s is not None:
            set_value(s, v, owner)

    ior = g('IOR', 1.5)
    f0 = ((ior - 1.0) / (ior + 1.0)) ** 2
    put('Specular', max(0.0, 25.0 * f0 * g('Specular IOR Level', 0.5)))
    put('Specular Tint', 0.0)
    put('Sheen', g('Sheen Weight', 0.0))
    put('Sheen Tint', 0.0)
    put('Clearcoat', g('Coat Weight', 0.0))
    put('Clearcoat Roughness', g('Coat Roughness', 0.03))
    put('Transmission', g('Transmission Weight', 0.0))
    put('Subsurface', g('Subsurface Weight', 0.0))
    put('Subsurface Color', g('Base Color', [0.8, 0.8, 0.8, 1.0]))
    r = g('Subsurface Radius', [1.0, 0.2, 0.1])
    sc = g('Subsurface Scale', 0.05)
    put('Subsurface Radius', [x * sc for x in r])
    if g('Emission Strength', 0.0) > 0:
        put('Emission', g('Emission Color', [1, 1, 1, 1]))
    else:
        put('Emission', [0.0, 0.0, 0.0, 1.0])


def build_tree(nt, td, owner):
    nodes = nt.nodes
    for n in list(nodes):
        nodes.remove(n)
    made = {}
    for nd in td['nodes']:
        idname, fb = nd['idname'], None
        try:
            node = nodes.new(idname)
        except Exception:
            if idname == 'ShaderNodeMix':
                node, fb = nodes.new('ShaderNodeMixRGB'), 'mixrgb'
            else:
                warn('%s: node type %s is not available here' % (owner, idname))
                continue
        node.name = nd['name']
        node.label = nd.get('label', '')
        node.location = nd['location']
        node.width = nd.get('width', node.width)
        node.hide, node.mute = nd.get('hide', False), nd.get('mute', False)
        props = dict(nd['props'])
        if fb == 'mixrgb':
            props = {'blend_type': props.get('blend_type', 'MIX'), 'use_clamp': props.get('clamp_result', False)}
        set_props(node, props, owner + '/' + nd['name'])
        cr = nd.get('color_ramp')
        if cr:
            ramp = node.color_ramp
            for k in ('color_mode', 'interpolation', 'hue_interpolation'):
                try:
                    setattr(ramp, k, cr[k])
                except Exception as e:
                    warn('%s ramp %s: %s' % (owner, k, e))
            while len(ramp.elements) > 1:
                ramp.elements.remove(ramp.elements[-1])
            for j, (pos, col) in enumerate(cr['elements']):
                el = ramp.elements[0] if j == 0 else ramp.elements.new(pos)
                el.position, el.color = pos, col
        vals = {s['id']: s for s in nd['inputs']}
        for sd in nd['inputs']:
            s = find_input(node, sd['id'], fb)
            if s is None:
                continue
            set_value(s, sd.get('value'), owner + '/' + nd['name'])
            if sd.get('hide'):
                s.hide = True
        if idname == 'ShaderNodeBsdfPrincipled' and sock(node.inputs, 'Clearcoat') is not None:
            principled_v1(node, vals, owner)
        made[nd['name']] = (node, fb)
    for ld in td['links']:
        a, b = made.get(ld['from_node']), made.get(ld['to_node'])
        if not a or not b:
            continue
        fs = find_output(a[0], ld['from_socket'], a[1])
        ts = find_input(b[0], ld['to_socket'], b[1])
        if fs is None or ts is None:
            warn('%s: link %s.%s -> %s.%s has no match here' % (owner, ld['from_node'], ld['from_socket'],
                                                                ld['to_node'], ld['to_socket']))
            continue
        lk = nt.links.new(fs, ts)
        if ld.get('muted'):
            lk.is_muted = True
    return made


# ------------------------------------------------------------------------------------ meshes
def build_mesh(md):
    p = 'mesh/%d/' % md['i']
    co = blob(p + 'co', 'f')
    loops = blob(p + 'loops', 'i')
    fsize = blob(p + 'fsize', 'i')
    verts = list(zip(co[0::3], co[1::3], co[2::3]))
    faces, k = [], 0
    for n in fsize:
        faces.append(loops[k:k + n])
        k += n
    me = bpy.data.meshes.new(md['name'])
    me.from_pydata(verts, [], faces)
    if len(me.polygons) != md['nf'] or len(me.loops) != md['nl']:
        warn('mesh %s: face/loop count changed' % md['name'])
    for j, ud in enumerate(md['uvs']):
        uv = me.uv_layers.new(name=ud['name'])
        a = blob(p + 'uv%d' % j, 'f')
        try:
            uv.data.foreach_set('uv', a)
        except Exception:
            uv.uv.foreach_set('vector', a)
        if ud.get('active'):
            me.uv_layers.active = uv
        if ud.get('active_render'):
            uv.active_render = True
    me.polygons.foreach_set('use_smooth', [bool(x) for x in blob(p + 'smooth', 'b')])
    if md['has_mat_index']:
        me.polygons.foreach_set('material_index', blob(p + 'mat', 'i'))
    for name in md['materials']:
        me.materials.append(bpy.data.materials.get(name) if name else None)
    if md['autosmooth'] and hasattr(me, 'use_auto_smooth'):
        me.use_auto_smooth = True          # Blender 3.x needs this for hardened / custom normals
        me.auto_smooth_angle = math.pi     # 180 deg: shading comes only from sharp marks, as in 4.1+
    if md['sharp']:
        pairs = blob(p + 'sharp', 'i')
        want = {tuple(sorted(pairs[q:q + 2])) for q in range(0, len(pairs), 2)}
        for e in me.edges:
            if tuple(sorted(e.vertices)) in want:
                e.use_edge_sharp = True
    me.update()
    if md['custom_normals']:
        cn = blob(p + 'cnor', 'f')
        try:
            me.normals_split_custom_set(list(zip(cn[0::3], cn[1::3], cn[2::3])))
        except Exception as e:
            warn('mesh %s custom normals: %s' % (md['name'], e))
    return me


# ------------------------------------------------------------------------------------ build
def main():
    wm = bpy.context.window_manager
    try:
        wm.progress_begin(0, 100)
    except Exception:
        pass

    log('Blender %s - data %s' % (bpy.app.version_string, DATA_PATH))
    main_scene = clean_file()
    tmpdir = tempfile.mkdtemp(prefix='rebuild_')

    # images
    for im in D['images']:
        path = os.path.join(tmpdir, im['file'])
        with open(path, 'wb') as fh:
            fh.write(Z.read('images/' + im['file']))
        img = bpy.data.images.load(path)
        img.name = im['name']
        try:
            img.colorspace_settings.name = im['colorspace']
            img.alpha_mode = im['alpha_mode']
        except Exception as e:
            warn('image %s: %s' % (im['name'], e))
        img.pack()
    # textures
    for td in D['textures']:
        t = bpy.data.textures.new(td['name'], td['type'])
        set_props(t, td['props'], 'texture ' + td['name'])
    progress(5)

    # materials and world
    for md in D['materials']:
        m = bpy.data.materials.new(md['name'])
        m.use_nodes = True
        set_props(m, md['settings'], 'material ' + md['name'])
        if hasattr(m, 'cycles') and hasattr(m.cycles, 'displacement_method'):
            m.cycles.displacement_method = md['displacement_method']
        elif hasattr(m, 'displacement_method'):
            m.displacement_method = md['displacement_method']
        if md.get('tree'):
            try:
                build_tree(m.node_tree, md['tree'], 'material ' + md['name'])
            except Exception as e:
                warn('material %s nodes failed: %s' % (md['name'], e))
            idn = {n['idname'] for n in md['tree']['nodes']}
            if hasattr(m, 'shadow_method') and 'ShaderNodeBsdfTransparent' in idn:
                m.shadow_method = 'HASHED'
    for wd in D['worlds']:
        w = bpy.data.worlds.new(wd['name'])
        w.color = wd['color'][:3]
        if wd.get('tree'):
            w.use_nodes = True
            build_tree(w.node_tree, wd['tree'], 'world ' + wd['name'])
    log('materials %d' % len(bpy.data.materials))
    progress(15)

    # meshes
    for j, md in enumerate(D['meshes']):
        try:
            build_mesh(md)
        except Exception as e:
            warn('mesh %s failed: %s' % (md['name'], e))
        if j % 40 == 0:
            progress(15 + 45 * j / len(D['meshes']))
    log('meshes %d' % len(bpy.data.meshes))

    # lights (Blender < 5 has no light temperature: bake it into the color)
    for ld in D['lights']:
        L = bpy.data.lights.new(ld['name'], ld['type'])
        props = dict(ld['props'])
        for k in ('type', 'use_temperature', 'temperature', 'color', 'energy', 'exposure', 'use_nodes'):
            props.pop(k, None)
        set_props(L, props, 'light ' + ld['name'])
        if hasattr(L, 'use_temperature'):
            L.use_temperature = ld['props'].get('use_temperature', False)
            L.temperature = ld['props'].get('temperature', 6500.0)
            L.color = ld['props']['color']
            L.energy = ld['props']['energy']
            if hasattr(L, 'exposure'):
                L.exposure = ld['props'].get('exposure', 0.0)
        else:
            c = ld['color_effective']
            mx = max(c) or 1.0
            L.color = [x / mx for x in c]
            L.energy = ld['energy_effective'] * mx
    # cameras
    for cd in D['cameras']:
        C = bpy.data.cameras.new(cd['name'])
        props = dict(cd['props'])
        t = props.pop('type', 'PERSP')
        C.type = t
        set_props(C, props, 'camera ' + cd['name'])
        set_props(C.dof, cd['dof'], 'camera ' + cd['name'] + '.dof')
    # light probes (EEVEE): 4.2+ SPHERE/VOLUME/PLANE = 3.x CUBEMAP/GRID/PLANAR
    ptypes = enum_ids(bpy.types.LightProbe, 'type')
    for pd in D['probes']:
        t = pd['type']
        if t not in ptypes:
            t = {'SPHERE': 'CUBEMAP', 'VOLUME': 'GRID', 'PLANE': 'PLANAR'}.get(t, t)
        P = bpy.data.lightprobes.new(pd['name'], t)
        set_props(P, pd['props'], 'probe ' + pd['name'],
                  rename={'resolution_x': 'grid_resolution_x', 'resolution_y': 'grid_resolution_y',
                          'resolution_z': 'grid_resolution_z'} if t == 'GRID' else None)
    progress(65)

    # objects
    for od in D['objects']:
        data = None
        if od['data']:
            data = {'MESH': bpy.data.meshes, 'LIGHT': bpy.data.lights, 'CAMERA': bpy.data.cameras,
                    'LIGHT_PROBE': bpy.data.lightprobes}[od['type']].get(od['data'])
        ob = bpy.data.objects.new(od['name'], data)
        for k, v in od['custom'].items():
            ob[k] = v
        for vg in od.get('vertex_groups', []):
            g = ob.vertex_groups.new(name=vg['name'])
            g.lock_weight = vg['lock']
            for idx, w in zip(vg['idx'], vg['w']):
                g.add([idx], w, 'REPLACE')
        for mdd in od['modifiers']:
            try:
                mod = ob.modifiers.new(mdd['name'], mdd['type'])
            except Exception as e:
                warn('%s modifier %s: %s' % (od['name'], mdd['type'], e))
                continue
            set_props(mod, mdd['props'], '%s/%s' % (od['name'], mdd['name']))
            set_props(mod, mdd['show'], '%s/%s' % (od['name'], mdd['name']))
    log('objects %d' % len(bpy.data.objects))

    stage('collections, parents and scenes', lambda: build_scenes(main_scene))
    stage('animation and white balance', build_animation)
    stage('text blocks', build_texts)
    return finish()


def stage(name, fn):
    try:
        fn()
    except Exception:
        import traceback
        warn('stage "%s" stopped early: %s' % (name, traceback.format_exc().strip().splitlines()[-1]))
        traceback.print_exc()


def build_scenes(main_scene):
    # collections
    for cd in D['collections']:
        bpy.data.collections.new(cd['name'])
    for cd in D['collections']:
        c = bpy.data.collections[cd['name']]
        for ch in cd['children']:
            c.children.link(bpy.data.collections[ch])
        for on in cd['objects']:
            c.objects.link(bpy.data.objects[on])
        c.hide_render, c.hide_viewport, c.hide_select = cd['hide_render'], cd['hide_viewport'], cd['hide_select']

    # parents, then transforms (local = parent_inverse * basis, as in the source)
    for od in D['objects']:
        ob = bpy.data.objects[od['name']]
        if od['parent']:
            ob.parent = bpy.data.objects[od['parent']]
            ob.matrix_parent_inverse = Matrix(od['matrix_parent_inverse'])
        pr = dict(od['props'])
        ob.rotation_mode = pr.pop('rotation_mode', 'XYZ')
        set_props(ob, pr, od['name'])
    progress(75)

    # scenes
    for j, sd in enumerate(D['scenes']):
        sc = main_scene if j == 0 else bpy.data.scenes.new(sd['name'])
        sc.name = sd['name']
        for ch in sd['children']:
            sc.collection.children.link(bpy.data.collections[ch])
        for on in sd['objects']:
            sc.collection.objects.link(bpy.data.objects[on])
        sc.frame_start, sc.frame_end, sc.frame_step = sd['frame_start'], sd['frame_end'], sd['frame_step']
        sc.camera = bpy.data.objects.get(sd['camera']) if sd['camera'] else None
        sc.world = bpy.data.worlds.get(sd['world']) if sd['world'] else None
        set_props(sc.render, sd['render'], sc.name + '.render')
        set_props(sc.render.image_settings, sd['image'], sc.name + '.image')
        if hasattr(sc, 'cycles'):
            set_props(sc.cycles, sd['cycles'], sc.name + '.cycles')
        set_props(sc.eevee, sd['eevee'], sc.name + '.eevee')
        if V < (4, 2, 0):  # EEVEE Legacy equivalents of the EEVEE Next settings
            for k, v in (('use_gtao', True), ('use_ssr', True), ('use_ssr_refraction', True),
                         ('use_soft_shadows', True), ('shadow_cube_size', '1024'),
                         ('shadow_cascade_size', '2048'), ('gi_diffuse_bounces', 3)):
                if hasattr(sc.eevee, k):
                    try:
                        setattr(sc.eevee, k, v)
                    except Exception as e:
                        warn('eevee %s: %s' % (k, e))
        vs, vd = sc.view_settings, sd['view']
        try:
            sc.display_settings.display_device = sd['display_device']
        except Exception:
            pass
        try:
            vs.view_transform = vd['view_transform']
        except Exception:
            vs.view_transform = 'Filmic'   # AgX arrived in Blender 4.0
        look_tail = vd['look'].split(' - ')[-1]
        for cand in (vd['look'], '%s - %s' % (vs.view_transform, look_tail), look_tail, 'None'):
            try:
                vs.look = cand
                break
            except Exception:
                continue
        vs.exposure, vs.gamma = vd['exposure'], vd['gamma']
        if hasattr(vs, 'white_balance_temperature'):
            set_props(vs, {k: vd[k] for k in ('use_white_balance', 'white_balance_temperature',
                                               'white_balance_tint') if k in vd}, sc.name + '.view')
        for vl_d, vl in zip(sd['view_layers'], [sc.view_layers[0]]):
            vl.name = vl_d['name']
            try:
                vl.update()   # newer Blender builds the layer tree lazily
            except Exception:
                pass
            for lc in walk_layers(vl.layer_collection):
                f = vl_d['collections'].get(lc.name)
                if f and lc != vl.layer_collection:
                    for k, v in f.items():
                        try:
                            setattr(lc, k, v)
                        except Exception:
                            pass
            for on in vl_d['hidden_objects']:
                ob = bpy.data.objects.get(on)
                if ob:
                    try:
                        ob.hide_set(True, view_layer=vl)
                    except Exception as e:
                        warn('hide %s: %s' % (on, e))
        for md in sd['markers']:
            mk = sc.timeline_markers.new(md['name'], frame=md['frame'])
            if md['camera']:
                mk.camera = bpy.data.objects.get(md['camera'])
        sc.frame_set(sd['frame_start'])

def build_animation():
    # pointers to objects that did not exist yet (camera focus empties, ...)
    for target, k, v, owner in DEFERRED:
        r = resolve(v)
        if r is None:
            warn('%s.%s: %s not found' % (owner, k, v['name']))
            continue
        try:
            setattr(target, k, r)
        except Exception as e:
            warn('%s.%s: %s' % (owner, k, e))

    # animation (legacy actions in Blender 3.x-4.3, slotted actions in 4.4+)
    wb_keys = {}
    used_actions = set()
    for ad in D['animations']:
        idb = getattr(bpy.data, ad['coll']).get(ad['name'])
        if idb is None:
            warn('animation target %s missing' % ad['name'])
            continue
        name = ad['action'] if ad['action'] not in used_actions else '%s_%s' % (ad['action'], ad['name'])
        used_actions.add(ad['action'])
        anim = idb.animation_data_create()
        act = bpy.data.actions.new(name)
        anim.action = act
        for fd in ad['fcurves']:
            try:
                idb.path_resolve(fd['path'])
            except Exception:
                if fd['path'] == 'view_settings.white_balance_temperature':
                    wb_keys[idb.name] = [(k[0], k[1]) for k in fd['keys']]
                else:
                    warn('%s: %s does not exist in this Blender' % (ad['name'], fd['path']))
                continue
            if hasattr(act, 'fcurves') and hasattr(act.fcurves, 'new'):
                fc = act.fcurves.new(fd['path'], index=fd['index'], action_group=fd['group'])
            else:
                fc = act.fcurve_ensure_for_datablock(idb, fd['path'], index=fd['index'],
                                                     group_name=fd['group'])
            kps = fc.keyframe_points
            kps.add(len(fd['keys']))
            for kp, k in zip(kps, fd['keys']):
                kp.co = (k[0], k[1])
                kp.interpolation = k[8]
                kp.easing = k[9]
                kp.handle_left_type, kp.handle_right_type = k[6], k[7]
                kp.handle_left = (k[2], k[3])
                kp.handle_right = (k[4], k[5])
            fc.extrapolation = fd['extrapolation']
            fc.update()

    # white balance: Blender < 4.3 has none, so apply the same 3x3 colour matrix (measured in 5.3)
    # in the compositor. It is applied to F12 / animation renders, not to the viewport.
    mats = D['wb_matrix']
    for sd in D['scenes']:
        sc = bpy.data.scenes[sd['name']]
        vd = sd['view']
        if hasattr(sc.view_settings, 'white_balance_temperature') or not vd.get('use_white_balance'):
            continue
        tint = vd.get('white_balance_tint', 3.0)

        def matrix(temp):
            key = '%d|%.1f' % (int(round(temp)), tint)
            if key not in mats:                           # nearest measured temperature (same tint first)
                def dist(k):
                    t, ti = k.split('|')
                    return (abs(float(ti) - tint) > 1e-6, abs(float(t) - temp))
                near = min(mats, key=dist)
                warn('no white balance matrix for %s, using %s' % (key, near))
                key = near
            return mats[key]

        sc.use_nodes = True
        nt = sc.node_tree
        for n in list(nt.nodes):
            nt.nodes.remove(n)
        N = nt.nodes
        rl = N.new('CompositorNodeRLayers')
        rl.location = (-700, 0)
        try:
            sep, comb = N.new('CompositorNodeSeparateColor'), N.new('CompositorNodeCombineColor')
            sep.mode = comb.mode = 'RGB'
        except Exception:               # Blender 3.0 - 3.2
            sep, comb = N.new('CompositorNodeSepRGBA'), N.new('CompositorNodeCombRGBA')
        sep.location, comb.location = (-500, 0), (300, 0)
        frame_node = N.new('NodeFrame')
        frame_node.label = 'White balance (emulated, 3x3 matrix)'
        nt.links.new(rl.outputs['Image'], sep.inputs[0])
        coef = {}
        for i in range(3):
            prev = None
            for j in range(3):
                m = N.new('CompositorNodeMath')
                m.name = 'WB_m%d%d' % (i, j)
                m.label = 'WB %s<-%s' % ('RGB'[i], 'RGB'[j])
                m.operation = 'MULTIPLY_ADD'
                m.use_clamp = False
                m.location = (-300 + 180 * j, 260 - 180 * i)
                m.parent = frame_node
                nt.links.new(sep.outputs[j], m.inputs[0])
                if prev is None:
                    m.inputs[2].default_value = 0.0
                else:
                    nt.links.new(prev.outputs[0], m.inputs[2])
                coef[(i, j)] = m
                prev = m
            nt.links.new(prev.outputs[0], comb.inputs[i])
        nt.links.new(sep.outputs[3], comb.inputs[3])
        out = N.new('CompositorNodeComposite')
        out.location = (520, 0)
        vw = N.new('CompositorNodeViewer')
        vw.location = (520, -200)
        nt.links.new(comb.outputs[0], out.inputs['Image'])
        nt.links.new(comb.outputs[0], vw.inputs['Image'])

        def apply(M, frame=None):
            for (i, j), m in coef.items():
                m.inputs[1].default_value = M[i][j]
                if frame is not None:
                    m.inputs[1].keyframe_insert('default_value', frame=frame)

        apply(matrix(vd.get('white_balance_temperature', 6500)))
        keys = wb_keys.get(sc.name, [])
        for frame, temp in keys:
            apply(matrix(temp), frame)
        if keys and nt.animation_data and nt.animation_data.action:
            act = nt.animation_data.action
            for fc in (act.fcurves if hasattr(act, 'fcurves') else []):
                for kp in fc.keyframe_points:
                    kp.interpolation = 'CONSTANT'
        sc.frame_set(sd['frame_start'])


def build_texts():
    for td in D['texts']:
        t = bpy.data.texts.get(td['name']) or bpy.data.texts.new(td['name'])
        t.clear()
        t.write(Z.read('texts/' + td['file']).decode('utf-8'))


def finish():
    wm = bpy.context.window_manager

    # viewport: solid shading, frame everything
    try:
        for win in wm.windows:
            for area in win.screen.areas:
                if area.type == 'VIEW_3D':
                    area.spaces[0].shading.type = 'SOLID'
                    area.spaces[0].clip_end = max(area.spaces[0].clip_end, 500.0)
    except Exception:
        pass

    out_path = os.path.join(os.path.dirname(os.path.abspath(DATA_PATH)), OUT_NAME)
    try:
        bpy.ops.wm.save_as_mainfile(filepath=out_path, compress=False)
    except Exception as e:   # folder not writable: save in the home folder instead
        warn('could not save next to the data file (%s)' % e)
        out_path = os.path.join(os.path.expanduser('~'), OUT_NAME)
        bpy.ops.wm.save_as_mainfile(filepath=out_path, compress=False)
    try:
        wm.progress_end()
    except Exception:
        pass
    msg = 'Saved %s  (%d objects, %d materials, %d warnings, %.0fs)' % (
        out_path, len(bpy.data.objects), len(bpy.data.materials), len(LOG), time.time() - T0)
    log(msg)
    for w in LOG[:40]:
        print('   warning:', w)
    return out_path, msg


OUT_PATH, MESSAGE = main()


def _draw(self, context):
    self.layout.label(text='The scene is rebuilt and saved:')
    self.layout.label(text=OUT_PATH)
    if LOG:
        self.layout.label(text='%d small warnings (Window > Toggle System Console to read them).' % len(LOG))


try:
    if bpy.context.window_manager.windows:
        bpy.context.window_manager.popup_menu(_draw, title=D.get('project', 'Rebuild'), icon='INFO')
except Exception:
    pass
