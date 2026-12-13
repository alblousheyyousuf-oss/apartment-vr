"""Render the animation shots - one PNG sequence per shot. Works in Blender 3.x, 4.x and 5.x.

Command line:
    blender -b Project_vNN.blend --python render_animation.py -- --preset final
    blender -b Project_vNN.blend --python render_animation.py -- --preset preview_cycles --shots ANIM_02,ANIM_08
    blender -b Project_vNN.blend --python render_animation.py -- --preset final --vertical
    blender -b Project_vNN.blend --python render_animation.py -- --preset final --samples 256 --fps 30
Inside Blender: Text Editor -> render_animation.py -> set PRESET / SHOTS / VERTICAL below -> Run Script.

Presets (sample counts: مثال من مشروع الشقة; the shot sheet's values win with --samples)
    preview_eevee   EEVEE, 64 samples (bake the EEVEE light probes of the animation collection first)
    preview_cycles  Cycles 32 samples + OpenImageDenoise
    final           Cycles 128 samples + OpenImageDenoise
All presets: light motion blur (shutter 0.30, مثال من مشروع الشقة; --shutter), the scene's fps (set it from the
sheet, or --fps), the scene's resolution. Horizontal shots render from the open scene,
vertical ones (--vertical, cameras ANIM_XX_V) from the scene whose name ends in '_Vertical'.
Shots are the cameras with the custom property 'anim_range' (anim_tools.camera sets it).
Run it on the user's computer with a GPU: a long animation is hours of work for a CPU-only machine.
Output: //renders/<SHOT>/<SHOT>_####.png next to the .blend.
"""
import sys
import bpy

PRESET = 'preview_cycles'   # 'preview_eevee' | 'preview_cycles' | 'final'
SHOTS = []                  # [] = all shots of the scene, or e.g. ['ANIM_01', 'ANIM_D2']
VERTICAL = False

argv = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
if '--preset' in argv:
    PRESET = argv[argv.index('--preset') + 1]
if '--shots' in argv:
    SHOTS = [s.strip() for s in argv[argv.index('--shots') + 1].split(',') if s.strip()]
if '--vertical' in argv:
    VERTICAL = True
SAMPLES = int(argv[argv.index('--samples') + 1]) if '--samples' in argv else None
FPS = int(argv[argv.index('--fps') + 1]) if '--fps' in argv else None
SHUTTER = float(argv[argv.index('--shutter') + 1]) if '--shutter' in argv else 0.30
assert PRESET in ('preview_eevee', 'preview_cycles', 'final'), PRESET

sc = (next((s for s in bpy.data.scenes if s.name.endswith("_Vertical")), None) if VERTICAL else None) or bpy.context.scene
r = sc.render
if FPS:
    r.fps, r.fps_base = FPS, 1.0
r.use_motion_blur, r.motion_blur_shutter = True, SHUTTER
r.use_persistent_data = True
r.use_overwrite, r.use_placeholder = False, True   # resume after a stop; two machines can share one shot
r.image_settings.file_format, r.image_settings.color_mode, r.image_settings.color_depth = 'PNG', 'RGB', '8'
if PRESET == 'preview_eevee':
    engines = [e.identifier for e in r.bl_rna.properties['engine'].enum_items]
    # Blender 4.2-4.5 call EEVEE 'BLENDER_EEVEE_NEXT'; 3.x and 5.x call it 'BLENDER_EEVEE'
    r.engine = 'BLENDER_EEVEE_NEXT' if 'BLENDER_EEVEE_NEXT' in engines else 'BLENDER_EEVEE'
    sc.eevee.taa_render_samples = SAMPLES or 64
else:
    r.engine = 'CYCLES'
    c = sc.cycles
    c.samples = SAMPLES or (32 if PRESET == 'preview_cycles' else 128)
    c.use_denoising, c.denoiser = True, 'OPENIMAGEDENOISE'
    c.adaptive_threshold = 0.05 if PRESET == 'preview_cycles' else 0.01

# objects that belong to stills only (e.g. a backplate for orthographic elevations) carry the custom property
# 'hide_in_animation'; they are hidden while the shots render and restored afterwards
hidden = [(o, o.hide_render) for o in bpy.data.objects if o.get('hide_in_animation')]
for o, _ in hidden:
    o.hide_render = True

cams = sorted([o for o in bpy.data.objects if o.type == 'CAMERA' and 'anim_range' in o
               and o.name.endswith('_V') == VERTICAL], key=lambda o: o['anim_range'][0])
for cam in cams:
    shot = cam.name
    if SHOTS and shot not in SHOTS and shot.replace('_V', '') not in SHOTS:
        continue
    s, e = cam['anim_range']
    sc.camera = cam
    sc.frame_start, sc.frame_end = s, e
    r.filepath = '//renders/%s/%s_' % (shot, shot)
    print('[render_animation] %s  frames %d-%d  preset %s  %g fps' % (shot, s, e, PRESET, r.fps / r.fps_base), flush=True)
    bpy.ops.render.render(animation=True, scene=sc.name)

for o, was in hidden:
    o.hide_render = was
print('[render_animation] done', flush=True)
