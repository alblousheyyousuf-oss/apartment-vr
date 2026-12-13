"""Geometry helpers + parametric procedural PBR material builders (Blender 4.x/5.x, Cycles).

Geometry (box, soft_box, lathe, grid_obj, MB mesh builder, light, aim) works in any build script.
The m_* builders CREATE materials from values you pass (colours in sRGB 0-255, sizes in metres); nothing here
holds a particular room's look. Use them only for the very first room when the input is images or a plan
(no .blend yet), or for a new material the user approved as an exception. When extending an existing design,
take the materials from its file with lib_build.mat().
materials_example_bedroom.py shows a complete palette built with these (مثال من مشروع الشقة).
"""
import bpy, bmesh, math, random
from math import pi, sin, cos, radians, sqrt
from mathutils import Vector, Matrix, Euler


# ----------------------------------------------------------------- colour
def lin(c):
    """sRGB 0-255 -> linear RGBA"""
    def f(x):
        x = x / 255.0
        return x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4
    return (f(c[0]), f(c[1]), f(c[2]), 1.0)


def sc(c, k):
    return (min(c[0] * k, 1.0), min(c[1] * k, 1.0), min(c[2] * k, 1.0), 1.0)


# ----------------------------------------------------------------- sockets
def si(node, key):
    if isinstance(key, int):
        return node.inputs[key]
    for s in node.inputs:
        if s.identifier == key:
            return s
    for s in node.inputs:
        if s.name == key and s.enabled:
            return s
    for s in node.inputs:
        if s.name == key:
            return s
    raise KeyError(f"{node.bl_idname}: no input {key!r}; have {[x.name for x in node.inputs]}")


def so(node, key=0):
    if isinstance(key, int):
        return node.outputs[key]
    for s in node.outputs:
        if s.identifier == key:
            return s
    for s in node.outputs:
        if s.name == key and s.enabled:
            return s
    for s in node.outputs:
        if s.name == key:
            return s
    raise KeyError(f"{node.bl_idname}: no output {key!r}; have {[x.name for x in node.outputs]}")


class Mat:
    """Tiny node-graph builder."""

    def __init__(self, name):
        self.m = bpy.data.materials.new(name)
        try:
            self.m.use_nodes = True
        except Exception:
            pass
        self.nt = self.m.node_tree
        self.nt.nodes.clear()
        self.out = self.nt.nodes.new('ShaderNodeOutputMaterial')
        self._tc = None

    def n(self, t, **kw):
        nd = self.nt.nodes.new(t)
        ins = kw.pop('inputs', None)
        for k, v in kw.items():
            setattr(nd, k, v)
        if ins:
            for k, v in ins.items():
                self.set(si(nd, k), v)
        return nd

    def set(self, sock, v):
        if isinstance(v, bpy.types.NodeSocket):
            self.nt.links.new(v, sock)
        elif isinstance(v, bpy.types.Node):
            self.nt.links.new(v.outputs[0], sock)
        else:
            sock.default_value = v

    def surface(self, sh):
        self.set(si(self.out, 'Surface'), sh)

    def tc(self, which='Object'):
        if self._tc is None:
            self._tc = self.n('ShaderNodeTexCoord')
        return so(self._tc, which)

    # -- texture helpers --
    def noise(self, vec, scale, detail=2.0, rough=0.5, dist=0.0, lac=2.0):
        nd = self.n('ShaderNodeTexNoise')
        nd.noise_dimensions = '3D'
        self.set(si(nd, 'Vector'), vec)
        si(nd, 'Scale').default_value = scale
        si(nd, 'Detail').default_value = detail
        si(nd, 'Roughness').default_value = rough
        si(nd, 'Distortion').default_value = dist
        si(nd, 'Lacunarity').default_value = lac
        return nd

    def wave(self, vec, scale, direction='X', dist=0.0, detail=2.0, dscale=1.0, drough=0.5, profile='SIN'):
        nd = self.n('ShaderNodeTexWave')
        nd.wave_type = 'BANDS'
        nd.bands_direction = direction
        nd.wave_profile = profile
        self.set(si(nd, 'Vector'), vec)
        si(nd, 'Scale').default_value = scale
        si(nd, 'Distortion').default_value = dist
        si(nd, 'Detail').default_value = detail
        si(nd, 'Detail Scale').default_value = dscale
        si(nd, 'Detail Roughness').default_value = drough
        return nd

    def voronoi(self, vec, scale, feature='F1', rand=1.0):
        nd = self.n('ShaderNodeTexVoronoi')
        nd.feature = feature
        self.set(si(nd, 'Vector'), vec)
        si(nd, 'Scale').default_value = scale
        si(nd, 'Randomness').default_value = rand
        return nd

    def mapv(self, vec, scale=(1, 1, 1), rot=(0, 0, 0), loc=(0, 0, 0)):
        nd = self.n('ShaderNodeMapping')
        self.set(si(nd, 'Vector'), vec)
        si(nd, 'Scale').default_value = scale
        si(nd, 'Rotation').default_value = rot
        si(nd, 'Location').default_value = loc
        return so(nd, 'Vector')

    def math(self, op, a, b=None, c=None, clamp=False):
        nd = self.n('ShaderNodeMath')
        nd.operation = op
        nd.use_clamp = clamp
        self.set(nd.inputs[0], a)
        if b is not None:
            self.set(nd.inputs[1], b)
        if c is not None:
            self.set(nd.inputs[2], c)
        return nd.outputs[0]

    def mix(self, fac, a, b, blend='MIX'):
        nd = self.n('ShaderNodeMix')
        nd.data_type = 'RGBA'
        nd.blend_type = blend
        self.set(si(nd, 'Factor_Float'), fac)
        self.set(si(nd, 'A_Color'), a)
        self.set(si(nd, 'B_Color'), b)
        return so(nd, 'Result_Color')

    def ramp(self, fac, stops, interp='LINEAR'):
        nd = self.n('ShaderNodeValToRGB')
        cr = nd.color_ramp
        cr.interpolation = interp
        els = cr.elements
        els[0].position = stops[0][0]
        els[0].color = stops[0][1]
        els[1].position = stops[-1][0]
        els[1].color = stops[-1][1]
        for pos, col in stops[1:-1]:
            e = els.new(pos)
            e.color = col
        self.set(nd.inputs[0], fac)
        return nd

    def bump(self, h, strength, dist, normal=None):
        nd = self.n('ShaderNodeBump')
        si(nd, 'Strength').default_value = strength
        si(nd, 'Distance').default_value = dist
        self.set(si(nd, 'Height'), h)
        if normal is not None:
            self.set(si(nd, 'Normal'), normal)
        return so(nd, 'Normal')

    def bsdf(self, base, rough, metal=0.0, spec=0.5, normal=None, sheen=0.0, sheen_rough=0.5,
             coat=0.0, coat_rough=0.05, aniso=0.0, transmission=0.0, sss=0.0, alpha=None, fb=None, fr=None):
        p = self.n('ShaderNodeBsdfPrincipled')
        if fb is not None:      # export fallback (FBX/glTF read the unlinked value)
            si(p, 'Base Color').default_value = fb
            self.m.diffuse_color = fb
        if fr is not None:
            si(p, 'Roughness').default_value = fr
            self.m.roughness = fr
        self.set(si(p, 'Base Color'), base)
        self.set(si(p, 'Roughness'), rough)
        si(p, 'Metallic').default_value = metal
        si(p, 'Specular IOR Level').default_value = spec
        if normal is not None:
            self.set(si(p, 'Normal'), normal)
        si(p, 'Sheen Weight').default_value = sheen
        si(p, 'Sheen Roughness').default_value = sheen_rough
        si(p, 'Coat Weight').default_value = coat
        si(p, 'Coat Roughness').default_value = coat_rough
        si(p, 'Anisotropic').default_value = aniso
        si(p, 'Transmission Weight').default_value = transmission
        si(p, 'Subsurface Weight').default_value = sss
        if alpha is not None:
            self.set(si(p, 'Alpha'), alpha)
        return p

    def mixsh(self, fac, a, b):
        nd = self.n('ShaderNodeMixShader')
        self.set(nd.inputs[0], fac)
        self.set(nd.inputs[1], a)
        self.set(nd.inputs[2], b)
        return nd

    def emission(self, color, strength):
        em = self.n('ShaderNodeEmission')
        self.set(si(em, 'Color'), color)
        si(em, 'Strength').default_value = strength
        return em


# ================================================================ MATERIALS
def m_paint(name, srgb, rough=0.9, var=0.04, bumpk=0.05):
    M = Mat(name)
    oc = M.tc('Object')
    n1 = M.noise(oc, 1.6, detail=6, rough=0.55)
    n2 = M.noise(oc, 70.0, detail=3, rough=0.5)
    base = lin(srgb)
    col = M.ramp(so(n1, 'Factor'), [(0.3, sc(base, 1 - var)), (0.7, sc(base, 1 + var * 0.6))])
    h = M.math('ADD', M.math('MULTIPLY', so(n1, 'Factor'), 0.4), M.math('MULTIPLY', so(n2, 'Factor'), 0.6))
    nrm = M.bump(h, bumpk, 0.002)
    r = M.math('ADD', rough, M.math('MULTIPLY', so(n2, 'Factor'), 0.06), clamp=True)
    M.surface(M.bsdf(so(col, 'Color'), r, spec=0.32, normal=nrm, fb=base, fr=rough))
    return M.m


def m_wood(name, dark, mid, light, rough=0.5, ring_scale=16.0, ring=0.45, spec=0.5, coat=0.0):
    """UV-mapped (metres, U = grain direction) veneer with streaks, figure, pores, micro-scratches."""
    M = Mat(name)
    uv = M.tc('UV')
    st = M.noise(M.mapv(uv, scale=(2.2, 95.0, 1.0)), 1.0, detail=8, rough=0.62)
    rg = M.wave(M.mapv(uv, scale=(0.32, 1.0, 1.0)), ring_scale, 'Y', dist=7.5, detail=4.0, dscale=1.4, drough=0.6)
    po = M.noise(M.mapv(uv, scale=(28.0, 950.0, 1.0)), 1.0, detail=2, rough=0.5)
    f = M.math('ADD', M.math('MULTIPLY', so(st, 'Factor'), 1 - ring), M.math('MULTIPLY', so(rg, 'Factor'), ring))
    col = M.ramp(f, [(0.22, lin(dark)), (0.5, lin(mid)), (0.80, lin(light))])
    pores = M.math('MULTIPLY', M.math('GREATER_THAN', so(po, 'Factor'), 0.63), 0.45)
    col2 = M.mix(pores, so(col, 'Color'), sc(lin(dark), 0.55))
    sv = M.mapv(M.mapv(uv, rot=(0, 0, radians(27))), scale=(5.0, 650.0, 1.0))
    scr = M.noise(sv, 1.0, detail=1.0, rough=0.5)
    scm = M.ramp(so(scr, 'Factor'), [(0.71, (0, 0, 0, 1)), (0.745, (1, 1, 1, 1))])
    r = M.math('ADD', rough, M.math('MULTIPLY', M.math('SUBTRACT', so(st, 'Factor'), 0.5), 0.12))
    r = M.math('ADD', r, M.math('MULTIPLY', so(scm, 'Color'), 0.16), clamp=True)
    h = M.math('ADD', M.math('MULTIPLY', so(rg, 'Factor'), 0.35),
               M.math('ADD', M.math('MULTIPLY', so(po, 'Factor'), 0.55), M.math('MULTIPLY', so(scm, 'Color'), -0.15)))
    nrm = M.bump(h, 0.10, 0.0008)
    M.surface(M.bsdf(col2, r, spec=spec, normal=nrm, coat=coat, coat_rough=0.15, fb=lin(mid), fr=rough))
    return M.m


def m_fabric(name, srgb, rough=0.85, sheen=1.0, sheen_rough=0.35, fine=600.0, bumpk=0.2, var=0.06):
    M = Mat(name)
    oc = M.tc('Object')
    n1 = M.noise(oc, 3.0, detail=4, rough=0.6)
    n2 = M.noise(oc, fine, detail=2, rough=0.6)
    base = lin(srgb)
    col = M.ramp(so(n1, 'Factor'), [(0.3, sc(base, 1 - var)), (0.7, sc(base, 1 + var))])
    nrm = M.bump(so(n2, 'Factor'), bumpk, 0.0004)
    M.surface(M.bsdf(so(col, 'Color'), rough, spec=0.3, normal=nrm, sheen=sheen, sheen_rough=sheen_rough, fb=base, fr=rough))
    return M.m


def m_linen(name, srgb, rough=0.88, scale=330.0, sheen=0.4):
    M = Mat(name)
    uv = M.tc('UV')
    wx = M.wave(uv, scale, 'X', dist=0.8, detail=1.0)
    wy = M.wave(uv, scale, 'Y', dist=0.8, detail=1.0)
    nz = M.noise(M.tc('Object'), 2.5, detail=4)
    slub = M.noise(M.mapv(uv, scale=(1.0, 60.0, 1.0)), 3.0, detail=2)
    h = M.math('ADD', M.math('MAXIMUM', so(wx, 'Factor'), so(wy, 'Factor')), M.math('MULTIPLY', so(slub, 'Factor'), 0.3))
    nrm = M.bump(h, 0.14, 0.0003)
    base = lin(srgb)
    col = M.ramp(so(nz, 'Factor'), [(0.3, sc(base, 0.955)), (0.7, sc(base, 1.02))])
    M.surface(M.bsdf(so(col, 'Color'), rough, spec=0.3, normal=nrm, sheen=sheen, sheen_rough=0.5, fb=base, fr=rough))
    return M.m


def m_knit(name, srgb):
    """Chunky rib-knit throw: ribs along V, stitch rows across."""
    M = Mat(name)
    uv = M.tc('UV')
    ribs = M.wave(uv, 26.0, 'X', dist=0.4, detail=1.0)
    rows = M.wave(M.mapv(uv, scale=(1.0, 1.0, 1.0)), 45.0, 'Y', dist=1.2, detail=2.0)
    nz = M.noise(M.tc('Object'), 180.0, detail=2)
    h = M.math('ADD', M.math('MULTIPLY', so(ribs, 'Factor'), 0.55),
               M.math('ADD', M.math('MULTIPLY', M.math('MULTIPLY', so(rows, 'Factor'), so(ribs, 'Factor')), 0.35),
                      M.math('MULTIPLY', so(nz, 'Factor'), 0.25)))
    nrm = M.bump(h, 0.55, 0.004)
    base = lin(srgb)
    col = M.ramp(h, [(0.2, sc(base, 0.7)), (0.8, sc(base, 1.25))])
    M.surface(M.bsdf(so(col, 'Color'), 0.92, spec=0.25, normal=nrm, sheen=1.0, sheen_rough=0.45, fb=base, fr=0.92))
    return M.m


def m_boucle(name, srgb, scale=240.0):
    M = Mat(name)
    oc = M.tc('Object')
    vo = M.voronoi(oc, scale)
    no = M.noise(oc, scale * 2.2, detail=2)
    h = M.math('ADD', so(vo, 'Distance'), M.math('MULTIPLY', so(no, 'Factor'), 0.6))
    nrm = M.bump(h, 0.65, 0.0018)
    base = lin(srgb)
    col = M.ramp(h, [(0.15, sc(base, 0.72)), (0.9, sc(base, 1.18))])
    M.surface(M.bsdf(so(col, 'Color'), 0.9, spec=0.25, normal=nrm, sheen=0.8, sheen_rough=0.5, fb=base, fr=0.9))
    return M.m


def m_rug(name, srgb):
    M = Mat(name)
    oc = M.tc('Object')
    n1 = M.noise(oc, 850.0, detail=2, rough=0.7)
    vo = M.voronoi(oc, 230.0)
    ab = M.noise(M.mapv(oc, scale=(1.0, 9.0, 1.0)), 2.0, detail=3)
    big = M.noise(oc, 1.3, detail=4)
    base = lin(srgb)
    f = M.math('ADD', M.math('MULTIPLY', so(ab, 'Factor'), 0.5), M.math('MULTIPLY', so(big, 'Factor'), 0.5))
    col = M.ramp(f, [(0.3, sc(base, 0.86)), (0.7, sc(base, 1.12))])
    col2 = M.mix(M.math('MULTIPLY', so(n1, 'Factor'), 0.45), so(col, 'Color'), sc(base, 0.55))
    h = M.math('ADD', so(n1, 'Factor'), M.math('MULTIPLY', so(vo, 'Distance'), 0.8))
    nrm = M.bump(h, 0.8, 0.003)
    M.surface(M.bsdf(col2, 0.85, spec=0.22, normal=nrm, sheen=1.0, sheen_rough=0.42, fb=base, fr=0.85))
    return M.m







def m_tile(name, tile_w, tile_h, c1, c2, grout, rough=0.15, grout_mm=2.5, mottle=None, vein=None, edge=None, bumpk=0.35):
    """Large-format tiles in a running bond (porcelain, stone): tile size in metres, colours sRGB 0-255.
    mottle / vein / edge default to shades of c2 / c1. UVs in real-world metres (box() world_uv)."""
    mottle = mottle or tuple(int(v * 0.94) for v in c2)
    vein = vein or tuple(int(v * 0.85) for v in c2)
    edge = edge or c1
    M = Mat(name)
    uv = M.tc('UV')
    oc = M.tc('Object')
    br = M.n('ShaderNodeTexBrick', offset=0.5, offset_frequency=2, squash=1.0, squash_frequency=2)
    M.set(si(br, 'Vector'), uv)
    si(br, 'Color1').default_value = lin(c1)
    si(br, 'Color2').default_value = lin(c2)
    si(br, 'Mortar').default_value = lin(grout)
    si(br, 'Scale').default_value = 1.0
    si(br, 'Mortar Size').default_value = grout_mm / 1000.0
    si(br, 'Mortar Smooth').default_value = 0.3
    si(br, 'Bias').default_value = 0.0
    si(br, 'Brick Width').default_value = tile_w
    si(br, 'Row Height').default_value = tile_h
    n1 = M.noise(oc, 1.3, detail=10, rough=0.6, dist=0.5)
    vn = M.wave(oc, 0.7, 'DIAGONAL', dist=11.0, detail=8.0, dscale=1.5, drough=0.65)
    veinm = M.ramp(so(vn, 'Factor'), [(0.0, (1, 1, 1, 1)), (0.05, (0, 0, 0, 1))])
    col = M.mix(M.math('MULTIPLY', so(n1, 'Factor'), 0.30), so(br, 'Color'), lin(mottle))
    col = M.mix(M.math('MULTIPLY', so(veinm, 'Color'), 0.16), col, lin(vein))
    mortar = so(br, 'Factor')
    r = M.math('ADD', rough, M.math('MULTIPLY', so(n1, 'Factor'), 0.07))
    r = M.math('ADD', r, M.math('MULTIPLY', mortar, 0.6), clamp=True)
    nrm = M.bump(M.math('SUBTRACT', 1.0, mortar), bumpk, 0.0015)
    M.surface(M.bsdf(col, r, spec=0.5, normal=nrm, fb=lin(edge), fr=0.18))
    return M.m


def m_metal_brushed(name, srgb, rough=0.30, aniso=0.55, grain=900.0):
    """Brushed (anodised) metal: grain runs along V; colour sRGB 0-255."""
    M = Mat(name)
    uv = M.tc('UV')
    br = M.noise(M.mapv(uv, scale=(2.0, grain, 1.0)), 1.0, detail=2)
    r = M.math('ADD', rough, M.math('MULTIPLY', so(br, 'Factor'), 0.08))
    nrm = M.bump(so(br, 'Factor'), 0.05, 0.0002)
    M.surface(M.bsdf(lin(srgb), r, metal=1.0, aniso=aniso, normal=nrm, fb=lin(srgb), fr=rough + 0.02))
    return M.m


def m_sheer_fabric(name, srgb, coverage=0.40, threads=520.0, translucent=None):
    """See-through woven fabric (voile): coverage 0..1 of the weave, colours sRGB 0-255."""
    M = Mat(name)
    uv = M.tc('UV')
    wx = M.wave(uv, threads, 'X')
    wy = M.wave(uv, threads, 'Y')
    th = M.math('MAXIMUM', so(wx, 'Factor'), so(wy, 'Factor'))
    nz = M.noise(M.tc('Object'), 5.0, detail=3)
    cov = M.math('ADD', coverage, M.math('MULTIPLY', th, 0.30))
    cov = M.math('ADD', cov, M.math('MULTIPLY', M.math('SUBTRACT', so(nz, 'Factor'), 0.5), 0.12), clamp=True)
    tr = M.n('ShaderNodeBsdfTranslucent', inputs={'Color': lin(translucent or srgb)})
    df = M.bsdf(lin(srgb), 0.9, spec=0.2, sheen=0.5)
    fabric = M.mixsh(0.55, df, tr)
    tp = M.n('ShaderNodeBsdfTransparent', inputs={'Color': (1, 1, 1, 1)})
    M.surface(M.mixsh(cov, tp, fabric))
    return M.m


def m_mesh(name, srgb, threads=260.0, open_=0.45):
    """Open mesh (task-chair back, perforated metal): holes cut with transparency."""
    M = Mat(name)
    uv = M.tc('UV')
    wx = M.wave(uv, threads, 'X')
    wy = M.wave(uv, threads, 'Y')
    holes = M.math('MULTIPLY', so(wx, 'Factor'), so(wy, 'Factor'))
    hm = M.math('GREATER_THAN', holes, open_)
    p = M.bsdf(lin(srgb), 0.45, spec=0.45, sheen=0.3)
    tp = M.n('ShaderNodeBsdfTransparent')
    M.surface(M.mixsh(hm, p, tp))
    return M.m


def m_simple(name, rgba, rough=0.5, metal=0.0, spec=0.5, coat=0.0, coat_rough=0.05, sheen=0.0, noise_bump=0.0):
    M = Mat(name)
    nrm = None
    if noise_bump > 0:
        nz = M.noise(M.tc('Object'), 120.0, detail=2)
        nrm = M.bump(so(nz, 'Factor'), noise_bump, 0.0005)
    M.surface(M.bsdf(rgba, rough, metal=metal, spec=spec, coat=coat, coat_rough=coat_rough, sheen=sheen, normal=nrm, fb=rgba, fr=rough))
    return M.m


def m_glass(name):
    """Architectural glass: fresnel glossy over transparent (light & camera rays pass straight)."""
    M = Mat(name)
    fr = M.n('ShaderNodeFresnel', inputs={'IOR': 1.52})
    gl = M.n('ShaderNodeBsdfGlossy', inputs={'Roughness': 0.0})
    tp = M.n('ShaderNodeBsdfTransparent', inputs={'Color': (0.90, 0.94, 0.93, 1)})
    M.surface(M.mixsh(fr, tp, gl))
    return M.m




def m_led(name, temp, strength=10.0):
    M = Mat(name)
    bb = M.n('ShaderNodeBlackbody', inputs={'Temperature': float(temp)})
    M.surface(M.emission(so(bb, 'Color'), strength))
    return M.m


def m_screen(name, strength=1.6):
    M = Mat(name)
    uv = M.tc('Generated')
    sep = M.n('ShaderNodeSeparateXYZ')
    M.set(si(sep, 'Vector'), uv)
    col = M.ramp(so(sep, 'Z'), [(0.0, (0.30, 0.38, 0.55, 1)), (1.0, (0.72, 0.78, 0.86, 1))])
    M.surface(M.emission(so(col, 'Color'), strength))
    return M.m


def m_backplate(name, img_path, strength):
    M = Mat(name)
    uv = M.tc('UV')
    im = M.n('ShaderNodeTexImage')
    im.image = bpy.data.images.load(img_path, check_existing=True)
    im.interpolation = 'Cubic'
    im.extension = 'EXTEND'
    M.set(si(im, 'Vector'), uv)
    em = M.emission(so(im, 'Color'), strength)
    lp = M.n('ShaderNodeLightPath')
    fac = M.math('MAXIMUM', so(lp, 'Is Camera Ray'), so(lp, 'Is Glossy Ray'))
    tp = M.n('ShaderNodeBsdfTransparent')
    M.surface(M.mixsh(fac, tp, em))
    return M.m


def m_leaf(name, srgb):
    M = Mat(name)
    oc = M.tc('Object')
    n = M.noise(oc, 35.0, detail=3)
    base = lin(srgb)
    col = M.ramp(so(n, 'Factor'), [(0.3, sc(base, 0.78)), (0.7, sc(base, 1.18))])
    p = M.bsdf(so(col, 'Color'), 0.42, spec=0.5, fb=base, fr=0.42)
    tr = M.n('ShaderNodeBsdfTranslucent')
    M.set(si(tr, 'Color'), so(col, 'Color'))
    M.surface(M.mixsh(0.28, p, tr))
    return M.m


def m_translucent_petal(name, srgb):
    M = Mat(name)
    base = lin(srgb)
    p = M.bsdf(base, 0.6, spec=0.3, sheen=0.4)
    tr = M.n('ShaderNodeBsdfTranslucent', inputs={'Color': base})
    M.surface(M.mixsh(0.4, p, tr))
    return M.m




# ================================================================ GEOMETRY
def smooth_all(me, on=True):
    me.polygons.foreach_set('use_smooth', [on] * len(me.polygons))


def new_mesh_obj(name, bm, coll, mats, loc=(0, 0, 0), smooth=False):
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    for m in mats:
        me.materials.append(m)
    if smooth:
        smooth_all(me)
    ob = bpy.data.objects.new(name, me)
    ob.location = loc
    coll.objects.link(ob)
    return ob


def add_bevel(ob, w, segs=2, harden=True, angle=40):
    m = ob.modifiers.new('Bevel', 'BEVEL')
    m.width = w
    m.segments = segs
    m.limit_method = 'ANGLE'
    m.angle_limit = radians(angle)
    if harden:
        smooth_all(ob.data)
        m.harden_normals = True
    return m


def add_subsurf(ob, lv=1, rlv=None):
    s = ob.modifiers.new('Subdivision', 'SUBSURF')
    s.levels = lv
    s.render_levels = lv if rlv is None else rlv
    smooth_all(ob.data)
    return s


_BOX_F = [((0, 1, 3, 2), 0), ((4, 6, 7, 5), 0), ((0, 4, 5, 1), 1), ((2, 3, 7, 6), 1), ((0, 2, 6, 4), 2), ((1, 5, 7, 3), 2)]


def bm_box(bm, c, d, mi=0, M=None, uv_off=(0, 0, 0), long_axis=None):
    uvl = bm.loops.layers.uv.verify()
    if long_axis is None:
        long_axis = max(range(3), key=lambda i: d[i])
    h = (d[0] / 2, d[1] / 2, d[2] / 2)
    loc = []
    for ix in (0, 1):
        for iy in (0, 1):
            for iz in (0, 1):
                loc.append(Vector(((2 * ix - 1) * h[0], (2 * iy - 1) * h[1], (2 * iz - 1) * h[2])) + Vector(c))
    vs = [bm.verts.new((M @ p) if M is not None else p) for p in loc]
    for idx, ax in _BOX_F:
        f = bm.faces.new([vs[i] for i in idx])
        f.material_index = mi
        others = [i for i in range(3) if i != ax]
        if long_axis in others:
            ua = long_axis
            va = [o for o in others if o != long_axis][0]
        else:
            ua, va = others
        for l, i in zip(f.loops, idx):
            p = loc[i] + Vector(uv_off)
            l[uvl].uv = (p[ua], p[va])
    return vs


def box(name, b, mat, coll, bevel=0.0015, segs=2, harden=True, long_axis=None, world_uv=False):
    x0, x1, y0, y1, z0, z1 = b
    c = Vector(((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2))
    d = (x1 - x0, y1 - y0, z1 - z0)
    bm = bmesh.new()
    bm_box(bm, (0, 0, 0), d, uv_off=(tuple(c) if world_uv else (0, 0, 0)), long_axis=long_axis)
    ob = new_mesh_obj(name, bm, coll, [mat], loc=c)
    if bevel > 0:
        add_bevel(ob, bevel, segs, harden)
    return ob


def soft_box(name, b, mat, coll, r=0.03, segs=3, subd=1):
    ob = box(name, b, mat, coll, bevel=r, segs=segs, harden=False)
    ob.modifiers['Bevel'].profile = 0.6
    add_subsurf(ob, subd, subd + 1)
    return ob


class MB:
    """Mesh builder: accumulate many parts into one object (one material slot per material)."""

    def __init__(self):
        self.bm = bmesh.new()
        self.uvl = self.bm.loops.layers.uv.verify()
        self.mats = []

    def mi(self, mat):
        if mat not in self.mats:
            self.mats.append(mat)
        return self.mats.index(mat)

    def box(self, b, mat, M=None, long_axis=None):
        x0, x1, y0, y1, z0, z1 = b
        c = ((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2)
        bm_box(self.bm, c, (x1 - x0, y1 - y0, z1 - z0), self.mi(mat), M, long_axis=long_axis)

    def cyl(self, c, r, h, mat, axis=(0, 0, 1), seg=24, r2=None, M=None, caps=True):
        axis = Vector(axis).normalized()
        q = axis.to_track_quat('Z', 'Y')
        mx = Matrix.Translation(Vector(c)) @ q.to_matrix().to_4x4()
        if M is not None:
            mx = M @ mx
        ret = bmesh.ops.create_cone(self.bm, cap_ends=caps, cap_tris=False, segments=seg, radius1=r,
                                    radius2=(r if r2 is None else r2), depth=h, matrix=mx, calc_uvs=True)
        idx = self.mi(mat)
        fs = set()
        for v in ret['verts']:
            fs.update(v.link_faces)
        for f in fs:
            f.material_index = idx

    def quad_strip(self, rows, mat, uvs=None, closed=False):
        """rows: list of rows of points (each row same length). makes a grid surface."""
        idx = self.mi(mat)
        V = [[self.bm.verts.new(p) for p in row] for row in rows]
        nu = len(rows[0])
        for j in range(len(rows) - 1):
            rng = range(nu if closed else nu - 1)
            for i in rng:
                i2 = (i + 1) % nu
                f = self.bm.faces.new((V[j][i], V[j][i2], V[j + 1][i2], V[j + 1][i]))
                f.material_index = idx
                if uvs:
                    for l, (jj, ii) in zip(f.loops, ((j, i), (j, i2), (j + 1, i2), (j + 1, i))):
                        l[self.uvl].uv = uvs[jj][ii]
        return V

    def tube(self, pts, radii, mat, sides=6, cap=True):
        pts = [Vector(p) for p in pts]
        if isinstance(radii, (int, float)):
            radii = [radii] * len(pts)
        n = len(pts)
        tangents = []
        for i in range(n):
            a = pts[max(i - 1, 0)]
            b = pts[min(i + 1, n - 1)]
            tangents.append((b - a).normalized())
        ref = Vector((0, 0, 1)) if abs(tangents[0].z) < 0.9 else Vector((1, 0, 0))
        nrm = tangents[0].cross(ref).normalized()
        rows = []
        for i in range(n):
            t = tangents[i]
            nrm = (nrm - t * nrm.dot(t))
            if nrm.length < 1e-6:
                nrm = t.orthogonal()
            nrm.normalize()
            bn = t.cross(nrm)
            rows.append([pts[i] + radii[i] * (cos(2 * pi * k / sides) * nrm + sin(2 * pi * k / sides) * bn) for k in range(sides)])
        V = self.quad_strip(rows, mat, closed=True)
        if cap:
            idx = self.mi(mat)
            for row, end in ((V[0], True), (V[-1], False)):
                try:
                    f = self.bm.faces.new(list(reversed(row)) if end else row)
                    f.material_index = idx
                except ValueError:
                    pass
        return V

    def build(self, name, coll, smooth=False, bevel=0.0, segs=2, subsurf=0, loc=None):
        bm = self.bm
        if loc is not None:
            for v in bm.verts:
                v.co -= Vector(loc)
        ob = new_mesh_obj(name, bm, coll, self.mats, loc=(loc or (0, 0, 0)), smooth=smooth)
        if bevel > 0:
            add_bevel(ob, bevel, segs, harden=not smooth)
        if subsurf:
            add_subsurf(ob, subsurf, subsurf)
        return ob


def lathe(name, prof, mats, coll, loc, seg=48, mat_idx=None, smooth=True, subd=0):
    """prof: list of (r, z). mat_idx: per-profile-segment material index list."""
    bm = bmesh.new()
    uvl = bm.loops.layers.uv.verify()
    rings = []
    for k in range(seg):
        a = 2 * pi * k / seg
        rings.append([bm.verts.new((r * cos(a), r * sin(a), z)) for (r, z) in prof])
    L = [0.0]
    for j in range(1, len(prof)):
        L.append(L[-1] + sqrt((prof[j][0] - prof[j - 1][0]) ** 2 + (prof[j][1] - prof[j - 1][1]) ** 2))
    for k in range(seg):
        k2 = (k + 1) % seg
        for j in range(len(prof) - 1):
            if prof[j][0] < 1e-6 and prof[j + 1][0] < 1e-6:
                continue
            vs = [rings[k][j], rings[k2][j], rings[k2][j + 1], rings[k][j + 1]]
            if prof[j][0] < 1e-6:
                vs = [rings[k][j], rings[k2][j + 1], rings[k][j + 1]]
            elif prof[j + 1][0] < 1e-6:
                vs = [rings[k][j], rings[k2][j], rings[k][j + 1]]
            try:
                f = bm.faces.new(vs)
            except ValueError:
                continue
            if mat_idx:
                f.material_index = mat_idx[j]
            for l in f.loops:
                pass
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-6)
    ob = new_mesh_obj(name, bm, coll, mats, loc=loc, smooth=smooth)
    if subd:
        add_subsurf(ob, subd, subd)
    return ob


def grid_points(nu, nv, fn):
    return [[fn(i, j) for i in range(nu)] for j in range(nv)]


def grid_obj(name, rows, mat, coll, uvs=None, smooth=True, loc=None):
    mb = MB()
    mb.quad_strip(rows, mat, uvs=uvs)
    return mb.build(name, coll, smooth=smooth, loc=loc)


def catmull(pts, n_per=8):
    pts = [Vector(p) for p in pts]
    out = []
    P = [pts[0]] + pts + [pts[-1]]
    for i in range(1, len(P) - 2):
        p0, p1, p2, p3 = P[i - 1], P[i], P[i + 1], P[i + 2]
        for k in range(n_per):
            t = k / n_per
            t2, t3 = t * t, t * t * t
            out.append(0.5 * ((2 * p1) + (-p0 + p2) * t + (2 * p0 - 5 * p1 + 4 * p2 - p3) * t2 + (-p0 + 3 * p1 - 3 * p2 + p3) * t3))
    out.append(pts[-1])
    return out


def aim(obj, target):
    d = (Vector(target) - obj.location).normalized()
    obj.rotation_euler = d.to_track_quat('-Z', 'Y').to_euler()


def light(name, ltype, loc, coll, power, temp=None, size=None, size_y=None, spot=None, blend=0.4, radius=None,
          target=None, rot=None, spread=None, shape='RECTANGLE'):
    L = bpy.data.lights.new(name, ltype)
    L.energy = power
    if temp is not None:                       # None = plain white; lib_build.light() fills in the room's temperature
        try:
            L.use_temperature = True
            L.temperature = temp
        except Exception:
            pass
    if ltype == 'AREA':
        L.shape = shape
        L.size = size or 0.1
        if size_y is not None:
            L.size_y = size_y
        if spread is not None:
            L.spread = radians(spread)
    if ltype == 'SPOT':
        L.spot_size = radians(spot or 45)
        L.spot_blend = blend
        L.show_cone = False
    if radius is not None and ltype in ('POINT', 'SPOT'):
        L.shadow_soft_size = radius
    ob = bpy.data.objects.new(name, L)
    ob.location = loc
    coll.objects.link(ob)
    if rot is not None:
        ob.rotation_euler = rot
    if target is not None:
        aim(ob, target)
    return ob
