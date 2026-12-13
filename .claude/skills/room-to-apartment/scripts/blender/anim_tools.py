"""Camera-animation helpers for shot sheets (phase 6 of room-to-apartment). Works in Blender 4.x and 5.x
(slotted actions) and 3.x (legacy actions).

    import anim_tools as A
    bpy.context.scene.render.fps = <sheet fps>   # render_animation.py and verify_anim.py use the scene's fps
    T = A.timeline([('ANIM_01', <frames>), ('ANIM_02', <frames>), ('ANIM_D1', <frames>)])   # from the shot sheet
    C = A.collection('Animation')            # next free number when the room numbers its collections
    F = A.focus('FOCUS_01', (<x>, <y>, <z>), C)
    cam = A.camera('ANIM_01', <lens>, F, T['ANIM_01'], C, fstop=<sheet f-number>)   # roll 0; no fstop = no DOF
    A.move(cam, (<x0>, <y0>, <eye>), (<x1>, <y1>, <eye>), A.trap(*T['ANIM_01'], r=<ease frames>))
    A.yaw(cam, <heading>)                                                        # level view, 0 = +X, 90 = +Y
    A.markers(bpy.context.scene, T)                                              # a marker binds each camera
    print(A.shot_table(T))
All numbers come from the shot sheet (مثال من مشروع الشقة: 24 fps, 144 frames per shot, 24 mm, f/4, eye 1.45 m,
ease 12+ frames, collection 14_Animation because the room had 01_..13_). The sensor defaults to the room's
(style.json sensor_mm) when lib_build.use_style() was called.

Profiles return [(frame, s, ds/dframe)] for s in 0..1 and feed move()/yaw(): smooth() is a cubic ease-in/out
(peak speed 1.5 x average); trap() adds a constant cruise between eased ramps of r frames, so a longer move
fits under a speed cap. Use r >= the sheet's ease frames so the first and last frames are very slow (clean cuts
in editing; مثال من مشروع الشقة: 12).
"""
from math import radians

import bpy
from mathutils import Vector


def timeline(shots, start=1):
    R, f = {}, start
    for name, length in shots:
        R[name] = (f, f + length - 1)
        f += length
    return R


def collection(name):
    """Animation collection; numbered like the room's collections when lib_build.use_style() was called."""
    try:
        import lib_build
        return lib_build.space(name)
    except ImportError:
        c = bpy.data.collections.get(name)
        if c is None:
            c = bpy.data.collections.new(name)
            bpy.context.scene.collection.children.link(c)
        return c


def fcurve(idb, path, index=0):
    ad = idb.animation_data
    act = ad.action
    if hasattr(ad, 'action_slot') and ad.action_slot is not None:          # Blender 4.4+ slotted actions
        from bpy_extras import anim_utils
        return anim_utils.action_get_channelbag_for_slot(act, ad.action_slot).fcurves.find(path, index=index)
    return act.fcurves.find(path, index=index)


def hermite(fc, pts):
    """Bezier keys whose handles reproduce an exact cubic Hermite profile: pts = [(frame, value, slope/frame)]."""
    byf = {round(k.co.x): k for k in fc.keyframe_points}
    for i, (fr, val, m) in enumerate(pts):
        k = byf[round(fr)]
        k.interpolation = 'BEZIER'
        k.handle_left_type = k.handle_right_type = 'FREE'
        dl = (fr - pts[i - 1][0]) / 3 if i else 1.0
        dr = (pts[i + 1][0] - fr) / 3 if i < len(pts) - 1 else 1.0
        k.handle_left = (fr - dl, val - m * dl)
        k.handle_right = (fr + dr, val + m * dr)


def anim(ob, path, i, pts):
    for fr, val, _ in pts:
        getattr(ob, path)[i] = val
        ob.keyframe_insert(path, index=i, frame=fr)
    hermite(fcurve(ob, path, i), pts)


def anim_scalar(idb, path, pts):
    for fr, val, _ in pts:
        setattr(idb, path, val)
        idb.keyframe_insert(path, frame=fr)
    hermite(fcurve(idb, path, 0), pts)


def smooth(f0, f1):
    return [(f0, 0.0, 0.0), (f1, 1.0, 0.0)]


def trap(f0, f1, r):
    v = 1.0 / ((f1 - f0) - r)
    d = v * r / 2
    return [(f0, 0.0, 0.0), (f0 + r, d, v), (f1 - r, 1.0 - d, v), (f1, 1.0, 0.0)]


def move(ob, p0, p1, prof, tail=None):
    """Animate location from p0 to p1 with a profile; tail=(frame, point) adds a still hold at the end."""
    for i in range(3):
        a, b = p0[i], p1[i]
        pts = [(fr, a + (b - a) * s, (b - a) * ds) for fr, s, ds in prof]
        if tail:
            pts.append((tail[0], tail[1][i], 0.0))
        anim(ob, 'location', i, pts)


def yaw(ob, a0, a1=None, prof=None):
    """Level camera (pitch 90, roll 0) looking at heading a0 (deg, 0 = +X, 90 = +Y); optional pan to a1."""
    ob.rotation_mode = 'XYZ'
    ob.rotation_euler = (radians(90), 0.0, radians(a0 - 90))
    if a1 is not None and a1 != a0:
        t0, t1 = radians(a0 - 90), radians(a1 - 90)
        anim(ob, 'rotation_euler', 2, [(fr, t0 + (t1 - t0) * s, (t1 - t0) * ds) for fr, s, ds in prof])


def focus(name, loc, coll, size=0.06):
    e = bpy.data.objects.new(name, None)
    e.empty_display_type, e.empty_display_size = 'SPHERE', size
    e.location = loc
    coll.objects.link(e)
    return e


def camera(name, lens, focus_obj, rng, coll, shift_y=0.0, vertical=False, clip=0.1, fstop=None, sensor=None):
    """Animation camera. fstop: the sheet's aperture (None = depth of field off). sensor: the sheet's, else the
    room's (style.json), else 36 mm."""
    if sensor is None:
        try:
            import lib_build
            sensor = lib_build.STYLE.get('sensor_mm')
        except ImportError:
            pass
    cd = bpy.data.cameras.new(name)
    cd.lens, cd.sensor_width = lens, float(sensor or 36.0)
    cd.sensor_fit = 'AUTO' if vertical else 'HORIZONTAL'     # the sensor width on the long side in both formats
    cd.clip_start, cd.clip_end = clip, 400.0
    cd.shift_y = shift_y                                      # frame verticals with shift, never tilt
    cd.dof.use_dof = fstop is not None
    if fstop is not None:
        cd.dof.aperture_fstop, cd.dof.focus_object = fstop, focus_obj
    ob = bpy.data.objects.new(name, cd)
    coll.objects.link(ob)
    ob.rotation_mode = 'XYZ'
    ob['anim_range'] = list(rng)
    return ob


def focus_move(F, p0, p1, f0, f1):
    move(F, p0, p1, smooth(f0, f1))


def markers(sc, ranges, suffix=''):
    """One timeline marker per shot at its first frame, bound to the camera of the same name."""
    for n, (s, _) in ranges.items():
        cam = bpy.data.objects.get(n + suffix)
        if cam is None:
            continue
        m = sc.timeline_markers.new(n + suffix, frame=s)
        m.camera = cam
    sc.frame_start = min(s for s, _ in ranges.values())
    sc.frame_end = max(e for _, e in ranges.values())


def shot_table(ranges, notes=None):
    rows = ['%-9s %5s-%-5s %6s  %s' % ('shot', 'from', 'to', 'lens', 'changes from the sheet')]
    for n, (s, e) in ranges.items():
        cam = bpy.data.objects.get(n)
        lens = '%.0f mm' % cam.data.lens if cam else '-'
        rows.append('%-9s %5d-%-5d %6s  %s' % (n, s, e, lens, (notes or {}).get(n, '')))
    return '\n'.join(rows)
