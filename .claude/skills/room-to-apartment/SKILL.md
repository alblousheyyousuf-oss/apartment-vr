---
name: room-to-apartment
description: Use to grow one designed room (a Blender file, images or a plan) into a complete space in the same design language - analysis, plan, space-by-space versions, cameras, animation shot sheet, optional Quest VR walkthrough. Arabic triggers include كمّل الشقة من الغرفة, صمم شقة كاملة من نفس التصميم, حوّل الغرفة لشقة.
---

# Room to apartment

Turn one finished room into a whole home (or office, villa, showroom) that looks as if the same designer
did everything at once. The room is the source of truth: every new space reuses its materials, measurements,
details, lighting and camera style, all read from the room itself. Work in phases with approvals. VR is an
optional last step.

Talk to the user in Gulf Arabic, directly. Keep previews low quality to save time ("صور المعاينة خلها بجودة
منخفضة عشان توفر وقت"). Values marked "مثال من مشروع الشقة" come from the first project this skill was built
on (a two-bedroom apartment around a 5x6 m master bedroom): they show the format, never the answer.

Files in this skill:
- `scripts/blender/`: analysis and house style, build helpers, rules audit, previews, fast-mode report,
  camera animation, checks, storyboard, render; `materials_example_bedroom.py` (مثال من مشروع الشقة).
- `scripts/compat/`: rebuild a file for an older Blender than the one it was made in.
- `scripts/vr/`: lightmap baking, web export, the WebXR viewer, tests, packaging (optional phase 7).
- `templates/`: the user's prompts in Arabic (00 room from a board, 01 analysis request and reply, 02 project
  brief, 03 shot sheet, 04 VR request) and 05, the message format for each approval.
- `scripts/README.md`: every script with its command line.

## Phase 0: before anything

Ask once, in one message, only what the files cannot tell you:
1. **Normal or fast mode**: "تبغى الوضع العادي ولا السريع؟"
   - العادي: موافقة على التحليل، والمخطط، وبعد كل مساحة.
   - السريع: موافقة على التحليل والمخطط بس. بعدها أبني كل المساحات ورا بعض، وأفحص كل نسخة وأصلح لحالي،
     وفي الآخر أرسل كل المعاينات في رسالة وحدة مع جدول.
   - في الوضعين: أي خامة جديدة أو أي تغيير في الغرفة الأصلية يوقف الشغل لين توافق.
2. **Blender version** on the user's computer (the splash screen shows it). A file saved by a newer Blender
   does not open in an older one: it shows only the default cube. Build for that version, or deliver with
   `scripts/compat` (see the mistakes section).
3. Their computer: GPU or not (EEVEE previews and animation renders happen there, not in this workspace).
4. The target: type and size, the list of spaces, and anything that must stay
   (مثال من مشروع الشقة: "شقة غرفتين 120 إلى 140 م²").

Input types:
- **.blend file**: the best case. Every value in phase 1 comes from the file.
- **Images or a plan only**: build the room first (template `templates/00_room_from_board.md`;
  `scripts/blender/lib_room.py` has geometry helpers and parametric material builders, and
  `materials_example_bedroom.py` shows a full palette built with them). The new room's own palette comes from its
  board or photos. Measurements come from the drawing's dimension labels; list every assumption and get it
  approved. That room then becomes v01.

Name versions `<Project>_v01.blend` (the original, untouched), `_v02`, `_v03`... Never overwrite a version.

## Phase 1: read the design language from the file

Run `scripts/blender/analyze_design.py <room.blend> <analysis_dir>`. It reads the file itself and writes:
- `design_language.json` / `.md`: materials with their codes (name, base colour hex, roughness, metal,
  transmission, emission, textures), lights grouped by type and colour temperature, emissive materials, colour
  management, world, cameras with their per-shot look, recurring dimensions, repeated elements and their pitch,
  instances, collections, naming prefixes, decor density.
- `style.json`, the house style every new space inherits: camera lens, eye height, sensor, two-point or not,
  view transform, look, exposure and white balance (per camera when the room stores them), ceiling height, door
  size, plan cut height, elevation height, main light colour temperature, and whether collections are numbered
  (and the next free number).

Do not describe the design from memory or from the renders: every value you send comes from these files.
Open the objects the report names when something is unclear. Then send the analysis
(`templates/01_design_analysis.md` gives the request and the reply format):
- Materials by family, each with its code and colour: wood, surfaces, floor (with tile size), fabrics, metals,
  ceramics, stone, glass, lights.
- Recurring architectural elements, recurring measurements, lighting with colour temperatures and the camera
  look, level of detail and decor density, naming and organisation, all as found in the file.
- The house style values from `style.json`, in plain words.

End with "كل مساحة جديدة بتستخدم هذي العناصر نفسها". **Wait for approval** (both modes).

## Phase 2: plan on a Whiteboard before building

Draw the layout on a Whiteboard artifact (list the artifact types, create from the Whiteboard type): every space
as a box with its name, size and area, the original room in place and marked unchanged, doors and openings,
circulation, windows and views, and the total area against the target. Next to it, list the questions that need
the user's decision, each with your recommended answer (مثال من مشروع الشقة: balcony depth, a hidden door into
the master lobby, the size of the second bedroom).

Send the link and the questions. **Wait for approval and the answers** (both modes). Update the board.

## Phase 3: build the spaces

Every version adds one space: `build_vNN.py` opens v(NN-1), adds that space, saves vNN. Use
`scripts/blender/lib_build.py`: `use_style(style.json)` first, then `space`, `mat`, `inst`, `group`, `merge`,
`wall`, `camera`, `plan_camera`, `light`, `save_version`. Geometry is specific to each project; the helpers,
house style and rules are not. Floors, ceilings and lighting continue across spaces without a break in style.

After every version run
`audit_version.py v(NN-1).blend vNN.blend --original v01.blend --json audit_vNN.json`:
- **PASS**: go on.
- **FIX** (exit 1): an earlier new space changed by accident, naming, an object outside a space collection.
  Fix it and re-run, in both modes. Read the warnings too: identical meshes that are not instances become
  instances.
- **STOP** (exit 2): a material that is not in the design, a copy like `M_Wood.001`, or any change to an object
  of the original room. Stop in **both** modes, explain what and why, and wait for the user's yes. A yes for a
  material: `lib_build.approve_new_material(code, reason)`. A yes for touching the room: `--allow-moved`.

Then, by mode:
- **Normal mode.** Render low-quality previews (`render_preview.py`, about 960x540, 16 samples) of the space's
  camera and the plan, send them with what was added, sizes, materials reused in a new role and the audit
  result, and **wait for approval before the next space**.
- **Fast mode.** Do not stop between spaces. Build, audit, fix, go on until all spaces are built. Then render
  the previews and send one message with all of them and the table from
  `space_report.py v01.blend vLAST.blend report.md audit_v02.json audit_v03.json ...`: المساحة، المقاس،
  المساحة م²، الخامات المستخدمة، نتيجة الفحص (size and area from each space's floor objects; ≈ when a space has
  none). Mention any version that needed fixes before it passed.

Changes the user asks for after seeing previews (in either mode) go into **one** new version together, never
into an old file (مثال من مشروع الشقة: v09 = "3 bar stools at the island + a more matte white stone + rename the
scene").

## Phase 4: fixed rules (all phases, both modes)

From the user's brief, enforced by `lib_build.py` and `audit_version.py`:
- "ممنوع أي أسلوب جديد أو خامات من خارج الغرفة": no new materials. An exception needs the user's yes first.
- "أعد استخدام نفس الخامات (نفس الـ datablocks، مو نسخ جديدة مشابهة)": take materials with `mat()`.
  Changing a shared material (e.g. its roughness) changes it everywhere: say so and get a yes first.
- "الغرفة تبقى كما هي بالضبط": the original room keeps every transform, mesh, material, modifier and camera.
- Naming as the room does it (phase 1 lists the prefixes): materials `M_`; stills `CAM_NN_Space_View`, `ELEV_`,
  `PLAN_`; animation `ANIM_XX` with `FOCUS_XX`; objects `Space_Element` (مثال من مشروع الشقة: `Kitchen_Island_Top`).
- One collection per space. When the room numbers its collections, `lib_build.space()` continues its numbering
  (مثال من مشروع الشقة: the room had 01_ to 13_, so the animation collection became 14_Animation).
- Instances (linked duplicates) for every repeated item: chairs, stools, lights, slats, handles.
- The room's ceiling height, door type and handles (from `style.json` and the analysis).

## Phase 5: cameras

- One perspective per space at least: `CAM_NN_Space_Perspective`, made with `lib_build.camera(name, (x, y), yaw)`
  so it gets the room's lens, eye height and sensor, level (shift for verticals, never tilt).
  (مثال من مشروع الشقة: 17.5 mm at 1.32 m, read from the bedroom's cameras.)
- The camera keeps the room's look (exposure, white balance) unless a space needs its own; then set it on that
  camera (`exposure=`, `white_balance=`), show it in the preview and get it approved
  (مثال من مشروع الشقة: the bathrooms were approved at +1.3 EV and 3600 K).
- A top plan of the whole project: `PLAN_<Project>_Top` with `plan_camera()`, cut at the room's own plan height.
- Elevations `ELEV_` where the brief asks, with `elevation_camera()`.

## Phase 6: animation from a shot sheet

The user sends a shot sheet (`templates/03_shot_sheet.md` shows the format). Follow it exactly; do not change the
design or the existing cameras; put everything new in one animation collection (`anim_tools.collection`).
- Per shot: camera `ANIM_XX`, its own frame range (`anim_tools.timeline`), a marker named after the shot bound to
  its camera (`anim_tools.markers`), the range stored as `anim_range`.
- Keys: Bezier with soft ease in and out, never an abrupt stop; slow ends for clean cuts (`anim_tools.trap` or
  `smooth`).
- Use the sheet's numbers for fps (set `scene.render.fps`; the render and the check use it), frames per shot,
  lens, eye height, speed and rotation limits, depth of field (`fstop=`; none = off), sensor (else the room's)
  (مثال من مشروع الشقة: 24 fps, 144 frames, ease 12 frames, max 0.4 m/s and 15 degrees, eye 1.45 m, roll 0,
  shift not tilt, 36 mm sensor, f/4 on `FOCUS_XX` empties).
- Never inside a wall or furniture in any frame, and no object suddenly cutting the frame.
- Vertical versions `ANIM_XX_V` (portrait, مثال من مشروع الشقة: 1080x1920) when asked, in a scene ending in `_Vertical`, reframed so the subject
  stays centred.
- Render settings in `render_animation.py`: preview (EEVEE on the user's GPU, or Cycles with few samples and
  denoise) and final (Cycles with more samples and denoise), light motion blur, PNG sequences per shot
  (the sheet's values win: `--samples`, `--fps`, `--shutter`).

Before sending: `verify_anim.py` with the sheet's limits (`--max-speed`, `--max-turn`, `--ease`) until every
shot is OK, then `storyboard.py` + `compose_storyboard.py` (first, middle and last frame per shot) as the
preview. Finish with the table the sheet asks for: shot, frame range, lens, and every change from the sheet with
the reason. Rendering the full animation is for the user's computer: give the command lines.

## Phase 7 (optional): walk through it in VR on Meta Quest

Only when the user asks. The result is a web page that runs in the Quest browser itself, no PC:
1. Copy `scripts/vr/vr_config.example.json` (مثال من مشروع الشقة) to the project as `vr_config.json`. Point
   `style` at phase 1's `style.json` (ceiling and eye heights, tint). Zones come from the approved plan; spots,
   per-space looks, special materials and doors from `config_helpers.py` (review its output).
2. Prepare and bake (Cycles): two lightmap atlases (a first pass, then the noisy faces again with more
   samples), an albedo atlas, OIDN denoise, noise-adaptive smoothing, the project's own look as a 3D LUT.
   Baking time grows with the lit area and the machine: time the first atlas, estimate the rest and tell the
   user before going on (مثال من مشروع الشقة: about an hour and a half for 130 m2 on a 2-core workspace).
3. Export: `model.glb` + `lm*.hdr` + `albedo.jpg` + `scene.json` (+ `backplate.jpg` when the project has one),
   and the viewer `scripts/vr/site` (three.js WebXR, per-space exposure and white balance, reflections captured on
   the headset).
4. Check it before sending: `tests/test_compare.py` against Cycles stills at the same cameras (aim for mean
   brightness within a few levels), `tests/test_viewer.py` screenshots of every spot.
5. Controls (tested with the simulated-headset hooks in `app.js`): left stick walks where you look, right stick
   turns smoothly (press it for 30-degree steps), trigger teleports, A/X next room, B/Y previous, left stick
   press shows controller diagnostics. Walls, furniture and glass stop you; the floor height follows.
6. Publish on https: the user creates an empty public GitHub repository; attach it, push `main` and a
   `gh-pages` branch (pushing gh-pages switched Pages on in the first project, the Pages API was not reachable),
   check the URL. Every update: bump `VERSION` in app.js, `PV` and `app.js?v=` in index.html, and version.json.
7. Tell the user plainly: **opening index.html as a file shows "جاري التحميل" forever** (the browser blocks the
   page from reading its own files); it must be opened from the https link. Give the first-load size of their
   project (the files in the site folder).

## Mistakes we made, and the fixes

- **EEVEE without a GPU.** This workspace has no GPU, so EEVEE cannot render here. Previews and checks use Cycles
  at low samples with denoise; EEVEE presets and light probes are set up for the user's machine.
- **Long animation renders.** A full set of shots is hours of CPU time, and background jobs stop when the session
  ends (مثال من مشروع الشقة: 11 shots at 1080p). Approve the motion with `verify_anim.py` and storyboard stills;
  the user renders with `render_animation.py` on their GPU (it skips finished frames, so a stopped render resumes).
- **Blender version.** A newer file opens as the default cube in an older Blender (مثال من مشروع الشقة: v08 from
  5.3 in the user's 3.4). Ask the version first. For an older Blender: `export_portable.py` + `rebuild_portable.py`
  rebuild the scene natively (Principled v2 to v1, AgX to Filmic when missing, light temperature baked into
  colour, white balance emulated in the compositor with matrices measured for the temperatures the file uses).
  Check every rebuild with `verify_rebuild.py`: node types the first project did not use may need mapping.
- **index.html opened as a file.** Nothing loads. Publish on https (or `python -m http.server` in the folder for a
  desktop look); the page says why when opened as a file.
- **Dark, pale or blotchy lighting in VR.**
  - Faces that are not lightmapped kept their old UVs and covered the atlas: the bake came out black.
    `vr_fixuv.py` collapses them.
  - Blender's own .hdr writer gamma-encodes the data: the viewer looked pale and cold. `hdr_io.py` writes RGBE
    itself and checks the round trip.
  - Bake alpha is fractional on island edges; re-saving pixels as EXR then distorts colours. Set alpha to 1 first.
  - Low-sample lightmaps of cove-lit rooms turned into blotches after denoising. Re-bake only the noisy faces with
    more samples (`vr_bake.py lmsub`), merge, denoise, then `vr_smooth2.py`.
  - Timeline markers switch the camera in reference renders: clear them before rendering Cycles stills.
  - Always compare the viewer with Cycles at the same cameras before sending.
- **Blender's Python.** On Windows the bundled Python is
  `C:\Program Files\Blender Foundation\Blender X.Y\X.Y\python\bin\python.exe` (useful for `-m http.server`).
  Run scripts on the user's machine with `blender -b file.blend --python script.py -- args`. In this workspace,
  `bpy` from pip exists for some versions only (4.2, 4.5, 5.3 here; none for 3.x); import `bmesh` after `bpy`.
- **VR head position.** `renderer.xr.getCamera().getWorldPosition()` ignores the rig (it returns play-space
  coordinates), so walking only went forward and turning swung the user around. Use the rig's own `camera`.
- **Stale page on the headset.** GitHub Pages caches for 10 minutes, so the user tested an old build. The page
  shows its version, reloads itself when version.json is newer, and links carry `?v=N`.
- **Blocked tools here.** Running downloaded executables (an extracted old Blender, gltfpack) and publishing the
  VR site as a claude.ai artifact were refused. Do not retry them; use the routes above.

## What to send at each gate

`templates/05_approval_messages.md` has the formats: the analysis, the plan questions, each version (normal
mode), the single fast-mode report, a STOP message, the shot table, and the VR delivery.
