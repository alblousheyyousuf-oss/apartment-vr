"""مثال من مشروع الشقة: the palette of the original master bedroom (Bedroom_5x6m_Master.blend), built with
lib_room's parametric builders plus the four materials whose look was written by hand for that room.

This is an EXAMPLE of how a first room's materials were made when there was no .blend yet. A new project builds
its own palette from its own room (its board, photos or file) - never reuse these values for another design.
When a .blend exists, phase 1 reads the materials from it and new spaces reuse them with lib_build.mat().

    import materials_example_bedroom as EX
    MAT = EX.bedroom_palette('/path/to/tex')        # dict: key -> material, same keys as the original build
"""
import os

from lib_room import (Mat, lin, si, so, m_paint, m_wood, m_fabric, m_linen, m_knit, m_boucle, m_rug, m_simple,
                      m_glass, m_led, m_screen, m_backplate, m_leaf, m_translucent_petal)


# ---- the four hand-written looks of the bedroom (kept verbatim so the example rebuilds the room exactly)
def m_porcelain(name):
    M = Mat(name)
    uv = M.tc('UV')
    oc = M.tc('Object')
    br = M.n('ShaderNodeTexBrick', offset=0.5, offset_frequency=2, squash=1.0, squash_frequency=2)
    M.set(si(br, 'Vector'), uv)
    si(br, 'Color1').default_value = lin((188, 186, 181))
    si(br, 'Color2').default_value = lin((177, 175, 171))
    si(br, 'Mortar').default_value = lin((112, 110, 106))
    si(br, 'Scale').default_value = 1.0
    si(br, 'Mortar Size').default_value = 0.0025
    si(br, 'Mortar Smooth').default_value = 0.3
    si(br, 'Bias').default_value = 0.0
    si(br, 'Brick Width').default_value = 1.2
    si(br, 'Row Height').default_value = 0.6
    n1 = M.noise(oc, 1.3, detail=10, rough=0.6, dist=0.5)
    vein = M.wave(oc, 0.7, 'DIAGONAL', dist=11.0, detail=8.0, dscale=1.5, drough=0.65)
    veinm = M.ramp(so(vein, 'Factor'), [(0.0, (1, 1, 1, 1)), (0.05, (0, 0, 0, 1))])
    c1 = M.mix(M.math('MULTIPLY', so(n1, 'Factor'), 0.30), so(br, 'Color'), lin((166, 162, 156)))
    c2 = M.mix(M.math('MULTIPLY', so(veinm, 'Color'), 0.16), c1, lin((150, 146, 140)))
    mortar = so(br, 'Factor')
    r = M.math('ADD', 0.15, M.math('MULTIPLY', so(n1, 'Factor'), 0.07))
    r = M.math('ADD', r, M.math('MULTIPLY', mortar, 0.6), clamp=True)
    nrm = M.bump(M.math('SUBTRACT', 1.0, mortar), 0.35, 0.0015)
    M.surface(M.bsdf(c2, r, spec=0.5, normal=nrm, fb=lin((185, 182, 177)), fr=0.18))
    return M.m


def m_alu_black(name):
    M = Mat(name)
    uv = M.tc('UV')
    br = M.noise(M.mapv(uv, scale=(2.0, 900.0, 1.0)), 1.0, detail=2)
    r = M.math('ADD', 0.30, M.math('MULTIPLY', so(br, 'Factor'), 0.08))
    nrm = M.bump(so(br, 'Factor'), 0.05, 0.0002)
    M.surface(M.bsdf(lin((16, 16, 17)), r, metal=1.0, aniso=0.55, normal=nrm, fb=lin((16, 16, 17)), fr=0.32))
    return M.m


def m_sheer(name):
    M = Mat(name)
    uv = M.tc('UV')
    wx = M.wave(uv, 520.0, 'X')
    wy = M.wave(uv, 520.0, 'Y')
    threads = M.math('MAXIMUM', so(wx, 'Factor'), so(wy, 'Factor'))
    nz = M.noise(M.tc('Object'), 5.0, detail=3)
    cov = M.math('ADD', 0.40, M.math('MULTIPLY', threads, 0.30))
    cov = M.math('ADD', cov, M.math('MULTIPLY', M.math('SUBTRACT', so(nz, 'Factor'), 0.5), 0.12), clamp=True)
    tr = M.n('ShaderNodeBsdfTranslucent', inputs={'Color': (0.92, 0.91, 0.88, 1)})
    df = M.bsdf((0.86, 0.85, 0.82, 1), 0.9, spec=0.2, sheen=0.5)
    fabric = M.mixsh(0.55, df, tr)
    tp = M.n('ShaderNodeBsdfTransparent', inputs={'Color': (1, 1, 1, 1)})
    M.surface(M.mixsh(cov, tp, fabric))
    return M.m


def m_mesh_fabric(name):
    M = Mat(name)
    uv = M.tc('UV')
    wx = M.wave(uv, 260.0, 'X')
    wy = M.wave(uv, 260.0, 'Y')
    holes = M.math('MULTIPLY', so(wx, 'Factor'), so(wy, 'Factor'))
    hm = M.math('GREATER_THAN', holes, 0.45)
    p = M.bsdf((0.010, 0.010, 0.011, 1), 0.45, spec=0.45, sheen=0.3)
    tp = M.n('ShaderNodeBsdfTransparent')
    M.surface(M.mixsh(hm, p, tp))
    return M.m


def bedroom_palette(tex_dir):
    """All materials of the original bedroom, keyed as in its build script (مثال من مشروع الشقة)."""
    MAT = {
    'paint_wall': m_paint('M_Paint_WarmGrey_Matte', (214, 209, 201)),
    'paint_panel': m_paint('M_Paint_OffWhite_Panel', (228, 225, 219), rough=0.86, var=0.03),
    'paint_ceiling': m_paint('M_Paint_Ceiling_White', (238, 237, 234), rough=0.92, var=0.02, bumpk=0.03),
    'floor': m_porcelain('M_Porcelain_Honed_1200x600'),
    'walnut': m_wood('M_Wood_Walnut_Veneer', (40, 27, 19), (74, 51, 35), (110, 79, 55), rough=0.46),
    'wood_dark': m_wood('M_Wood_Walnut_Dark_Slats', (26, 20, 16), (48, 37, 29), (72, 56, 43), rough=0.55),
    'wood_charcoal': m_wood('M_Wood_Charcoal_Veneer', (27, 26, 25), (42, 40, 38), (60, 57, 54), rough=0.56, ring=0.35),
    'uph_dark': m_fabric('M_Fabric_Suede_DarkGrey', (50, 50, 52), rough=0.88, sheen=0.65, sheen_rough=0.35, fine=700, bumpk=0.18),
    'velvet': m_fabric('M_Fabric_Velvet_Grey', (106, 106, 108), rough=0.82, sheen=0.85, sheen_rough=0.35, fine=900, bumpk=0.12),
    'linen_white': m_linen('M_Linen_White', (234, 232, 228)),
    'linen_grey': m_linen('M_Linen_LightGrey', (186, 185, 182)),
    'knit': m_knit('M_Knit_Charcoal_Runner', (54, 54, 56)),
    'boucle_dark': m_boucle('M_Boucle_Charcoal', (66, 65, 64)),
    'boucle_grey': m_boucle('M_Boucle_Grey', (156, 153, 148), scale=200.0),
    'rug': m_rug('M_Rug_Wool_Grey', (112, 111, 110)),
    'lacquer': m_simple('M_Lacquer_OffWhite_Matte', lin((226, 222, 214)), rough=0.40, spec=0.5, noise_bump=0.01),
    'pedestal': m_simple('M_Lacquer_Taupe_Matte', lin((140, 135, 128)), rough=0.45, spec=0.5, noise_bump=0.01),
    'shelf_back': m_simple('M_Lacquer_Shelf_Back', lin((214, 206, 194)), rough=0.5),
    'alu_black': m_alu_black('M_Alu_Black_Anodized_Brushed'),
    'black_matte': m_simple('M_Black_Matte_PowderCoat', lin((18, 18, 19)), rough=0.45, noise_bump=0.02),
    'black_gloss': m_simple('M_Black_Plastic_Satin', lin((10, 10, 11)), rough=0.25),
    'felt_black': m_simple('M_Felt_Black', lin((14, 14, 14)), rough=1.0, spec=0.1, sheen=0.5),
    'glass': m_glass('M_Glass_Architectural'),
    'tv_screen': m_simple('M_TV_Screen_Glass', (0.003, 0.003, 0.004, 1), rough=0.03, spec=0.6, coat=1.0, coat_rough=0.01),
    'sheer': m_sheer('M_Curtain_Sheer_Voile'),
    'blackout': m_fabric('M_Curtain_Blackout_Taupe', (68, 63, 58), rough=0.9, sheen=0.7, sheen_rough=0.4, fine=900, bumpk=0.15),
    'led3000': m_led('M_LED_3000K', 3000, 5.0),
    'led_strip_soft': m_led('M_LED_3000K_Soft', 3000, 2.2),
    'led2700': m_led('M_Lamp_Diffuser_2700K', 2700, 5.0),
    'white_inner': m_simple('M_Lamp_Inner_White', (0.80, 0.80, 0.78, 1), rough=0.6),
    'ceramic_black': m_simple('M_Ceramic_Black_Satin', lin((22, 22, 22)), rough=0.32, coat=0.3, noise_bump=0.03),
    'ceramic_grey': m_simple('M_Ceramic_Stone_Grey', lin((176, 172, 165)), rough=0.55, noise_bump=0.06),
    'ceramic_white': m_simple('M_Ceramic_White', lin((228, 226, 220)), rough=0.3),
    'olive': m_leaf('M_Leaf_Olive', (98, 112, 78)),
    'leaf_green': m_leaf('M_Leaf_Green', (56, 92, 46)),
    'branch': m_simple('M_Branch_Bark', lin((52, 38, 28)), rough=0.8, noise_bump=0.2),
    'blossom': m_translucent_petal('M_Blossom_Petal', (240, 228, 228)),
    'paper': m_simple('M_Book_Pages', lin((222, 214, 196)), rough=0.9),
    'book_a': m_simple('M_Book_Cover_Sand', lin((182, 168, 146)), rough=0.75),
    'book_b': m_simple('M_Book_Cover_Charcoal', lin((52, 52, 54)), rough=0.7),
    'book_c': m_simple('M_Book_Cover_White', lin((226, 224, 218)), rough=0.7),
    'book_d': m_simple('M_Book_Cover_Olive', lin((104, 104, 86)), rough=0.75),
    'book_e': m_simple('M_Book_Cover_Taupe', lin((132, 118, 104)), rough=0.75),
    'mesh': m_mesh_fabric('M_Chair_Mesh_Black'),
    'chair_fabric': m_fabric('M_Chair_Seat_Fabric', (30, 30, 31), rough=0.9, sheen=0.6, fine=800, bumpk=0.25),
    'laptop': m_simple('M_Alu_SpaceGrey', lin((120, 122, 126)), rough=0.35, metal=1.0),
    'screen': m_screen('M_Laptop_Screen', 1.4),
    'door': m_wood('M_Door_Charcoal_Oak', (30, 29, 28), (44, 42, 40), (58, 55, 52), rough=0.5, ring=0.3),
    'soil': m_simple('M_Soil', lin((40, 32, 26)), rough=1.0, noise_bump=0.5),
    'stone_white': m_simple('M_Stone_Polished_White', lin((230, 228, 222)), rough=0.2, noise_bump=0.02),
    'cable': m_simple('M_Cable_Black', lin((12, 12, 12)), rough=0.4),
    }
    MAT['bp_far'] = m_backplate('M_Exterior_Backplate', os.path.join(tex_dir, 'exterior_backplate.png'), 2.0)
    MAT['bp_near'] = m_backplate('M_Exterior_Backplate_Ortho', os.path.join(tex_dir, 'exterior_backplate.png'), 2.0)
    return MAT
