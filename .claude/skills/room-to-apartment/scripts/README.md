# Scripts

All Blender scripts run either with `bpy` installed as a Python module (`python3 script.py args`) or inside
Blender (`blender -b file.blend --python script.py -- args`). Match the Blender version to the user's when the
output is a .blend they will open. Paths below are relative to this folder.

## blender/ (phases 1 to 6)

| script | what it does | command |
|---|---|---|
| `analyze_design.py` | Phase 1. Reads the design language out of the file: materials with codes and colours, lights and temperatures, colour management, cameras, recurring sizes, repeated-element pitch, instances, collections, decor density. Writes `design_language.json` + `.md` and `style.json` (the house style new spaces inherit: lens, eye height, look, ceiling, door, plan cut, light temperature, collection numbering). | `python3 blender/analyze_design.py Room.blend analysis/` |
| `lib_build.py` | Phase 3 helpers: `use_style` (loads style.json), `open_version`, `space` (collection per space, numbered like the room's), `mat` (existing materials only), `approve_new_material`, `inst`/`group` (linked duplicates), `merge`, `wall`, `camera` (room's lens and eye height, level, look stored on it), `plan_camera` / `elevation_camera` (room's cut heights), `light` (room's main temperature), `save_version` (never overwrites). | `import lib_build as B` in a build script |
| `lib_room.py` | Geometry helpers (box, soft_box, lathe, grid, MB mesh builder, light, aim) and parametric material builders (paint, wood, fabric, linen, knit, boucle, rug, tile, brushed metal, sheer, mesh, glass, LED, screen, backplate, leaf): every look comes from the values you pass. They create materials: first room only, or approved exceptions. | imported by `lib_build` |
| `materials_example_bedroom.py` | مثال من مشروع الشقة: the bedroom's whole palette built with those builders. An example of the method, not values to reuse. | `EX.bedroom_palette(tex_dir)` |
| `audit_version.py` | After every version: PASS (0) / FIX (1: earlier new spaces changed, naming, collections) / STOP (2: unapproved or copied material, any change to the original room). Warns about instance candidates. | `python3 blender/audit_version.py P_v02.blend P_v03.blend --original P_v01.blend --json audit_v03.json [--allow-moved A,B]` |
| `space_report.py` | Fast mode: one table for the single message - space, size, area, materials used, audit result. | `python3 blender/space_report.py P_v01.blend P_v09.blend report.md audit_v02.json ...` |
| `render_preview.py` | Low-quality preview of one camera (uses the camera's exposure / white balance properties). | `python3 blender/render_preview.py P_v03.blend v03_<space>.png CAM_<NN>_<Space>_Perspective --res 960x540 --samples 16` |
| `anim_tools.py` | Phase 6: shot timeline, ANIM_ cameras (sheet's lens and f-number, room's sensor, focus empty, roll 0, shift), exact Hermite ease keys, `trap`/`smooth` profiles, `move`, `yaw`, markers, shot table. | `import anim_tools as A` |
| `verify_anim.py` | Every animation camera frame by frame: speed, turn, roll, ease frames, nearest geometry, inside test, markers. The shot sheet's limits are required; speeds use the scene's fps. | `python3 blender/verify_anim.py P_v10.blend --max-speed <m/s> --max-turn <deg> --ease <frames>` |
| `storyboard.py` | First / middle / last still per shot (small, few samples: approval only). | `python3 blender/storyboard.py P_v10.blend sb/` |
| `compose_storyboard.py` | Sheets with Arabic shot names from those stills. | `python3 blender/compose_storyboard.py sb/ storyboard.jpg shots.json` |
| `render_animation.py` | For the user's GPU machine: presets preview_eevee / preview_cycles / final (sample counts مثال من مشروع الشقة; `--samples`), the scene's fps (`--fps`), motion blur (`--shutter`), PNG per shot, vertical scene, resumes after a stop. | `blender -b P_v10.blend --python render_animation.py -- --preset final [--samples N]` |

## compat/ (when the user's Blender is older than the file)

1. `python3 compat/export_portable.py P_v10.blend P_v10_data.bin [render_animation.py]`
2. Send `rebuild_portable.py` + `P_v10_data.bin` (+ a short Arabic README). The user runs the script from
   Blender's Text Editor; it saves `P_v10_Blender<version>.blend` next to it.
3. Check it yourself in any version you have: `blender -b ... --python rebuild_portable.py -- P_v10_data.bin`,
   then `verify_rebuild.py rebuilt.blend P_v10_data.bin` (counts, world matrices over 12 frames, cameras).

Light colour temperatures are converted with values measured in Blender where known and the Planckian formula
otherwise (within 0.7%). White balance for Blender < 4.3 is emulated in the compositor with 3x3 matrices that
the exporter measures (`vr/measure_wb.py`) for every temperature the file uses; a missing one falls back to the
nearest with a warning.

## vr/ (phase 7, optional)

Copy `vr/vr_config.example.json` (مثال من مشروع الشقة) to the project folder as `vr_config.json`; set `style` to
phase 1's style.json (ceiling and eye heights, tint), the zones from the approved plan, and paste what
`config_helpers.py <final.blend> spots|looks|materials|doors` prints after reviewing it. Run from that folder (or
set `VR_CONFIG=/path/vr_config.json`). Time the first bake and estimate the rest for the user
(مثال من مشروع الشقة: 2 CPU cores, ~130 m2: prep 2 min, each 64-sample atlas 15 min, each quality pass 25 min).

```bash
S=<skill>/scripts/vr
python3 $S/vr_prep.py                 # open doors, classify materials, decimate, cut hidden faces, lightmap + albedo UVs
python3 $S/vr_join.py                 # one object per lightmap atlas, so each bake is one Cycles session
python3 $S/vr_fixuv.py                # collapse UVs of faces that must not write into the atlases
python3 $S/vr_bake.py measure         # paint averages, emission, ground radiance
python3 $S/vr_bake.py measure avg     # average colour of textured materials (for light transport)
python3 $S/vr_bake.py lm 0 0 1 64     # lightmap atlas 0 at 64 samples (time it); repeat for atlas 1
python3 $S/vr_bake.py lmnormal 0      # normals for the denoiser; repeat for atlas 1
python3 $S/vr_bake.py albedo 4096 VR_LM0   # textured albedo, one atlas object at a time (never two in parallel)
python3 $S/vr_bake.py albedo 4096 VR_LM1
python3 $S/vr_post.py lm 0            # dilate + OIDN denoise -> site/lm0.hdr (needs denoise_python, see below)
python3 $S/vr_post.py albedo          # -> site/albedo.jpg
gcc -O3 -march=native -ffast-math -fopenmp -o $S/csrc/lmsmooth2 $S/csrc/lmsmooth2.c -lm
python3 $S/vr_smooth2.py 0            # noise-adaptive smoothing -> site/lm0.hdr
# quality pass for noisy (cove-lit) rooms: re-bake only the noisy faces at 256 samples
python3 $S/vr_bake.py lmsub 0 256 0.4 && python3 $S/vr_post.py merge 0 64 256 && python3 $S/vr_post.py lm 0 && python3 $S/vr_smooth2.py 0
python3 $S/vr_lut.py                  # the project's view transform + look as a 33^3 LUT (lut.bin)
python3 $S/vr_export.py               # model.glb, scene.json (+ backplate.jpg); measures the zones' white balance
cp $S/site/index.html $S/site/app.js $S/site/version.json $S/site/README.txt <site>/
python3 $S/package_vr.py              # zip for any static host
```

- `denoise_python` in the config: a Python whose `bpy` is 4.2 (bpy 4.2 needs Python 3.11: make a 3.11 venv,
  then `pip install bpy==4.2.*`); the denoise script uses the 4.2 compositor API.
- `hdr_io.py`: RGBE writer/reader (Blender's own .hdr writer gamma-encodes data).
- `measure_wb.py`: the 3x3 matrix of Blender's view white balance for any temperature and tint (checked within
  0.0003 against independently measured matrices, مثال من مشروع الشقة: 4250 K and 3600 K at tint 3).
- `config_helpers.py`: drafts spots, per-camera looks, special/see-through materials and door leaves from the
  final .blend for vr_config.json (review before pasting).
- Viewer (`site/`): three.js 0.170 + three-mesh-bvh 0.8.3 from jsDelivr, WebXR `local-floor`. Bump `VERSION` in
  app.js, `PV` and `app.js?v=` in index.html, and `version.json` on every update.
- Tests (`tests/`, need Playwright + Chrome; put a local copy of three.js and three-mesh-bvh in `<test_site>/lib`
  and point the import map there, because jsDelivr may be blocked in the workspace):
  `cam_compare_prep.py` (camera poses) -> `ref_renders.py` (Cycles stills) -> `test_compare.py` (viewer at the same
  cameras + sheet) and `test_viewer.py` (every spot). The page has hooks for headset-free checks:
  `__fakeXR(on, [x, y, z], yawDeg)`, `__walk(pads, seconds)`, `__pose()`, `__teleport(x, y)`, `__goSpot(i)`,
  `__setCam(...)`.
- Publishing: the user creates an empty public repository; attach it with push access, push `main` and
  `main:gh-pages`, wait about a minute, fetch the page to confirm.
