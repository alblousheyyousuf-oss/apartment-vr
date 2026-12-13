"""Project settings for the VR pipeline. Every vr_*.py script imports this.

Reads vr_config.json from $VR_CONFIG, else the current folder, else this folder. Relative paths in it are
relative to the config file. See vr_config.example.json for every key (its values: مثال من مشروع الشقة).
"""
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
_path = os.environ.get('VR_CONFIG') or next((p for p in (os.path.join(os.getcwd(), 'vr_config.json'),
                                                        os.path.join(HERE, 'vr_config.json')) if os.path.exists(p)), None)
if not _path:
    raise SystemExit('vr_config.json not found: copy vr_config.example.json to your project folder, edit it, '
                     'and run the scripts from there (or set VR_CONFIG=/path/to/vr_config.json).')
CFG = json.load(open(_path, encoding='utf-8'))
BASE = os.path.dirname(os.path.abspath(_path))


def P(p):
    return p if os.path.isabs(p) else os.path.normpath(os.path.join(BASE, p))


# the original room's house style (style.json from analyze_design.py) fills the heights and tint not set here
STYLE = json.load(open(P(CFG['style']), encoding='utf-8')) if CFG.get('style') else {}
for _k, _sk in (('zone_height', 'ceiling_height_m'), ('probe_height', 'eye_height_m'), ('white_balance_tint', 'white_balance_tint')):
    if CFG.get(_k) is None and STYLE.get(_sk) is not None:
        CFG[_k] = STYLE[_sk]
CFG.setdefault('white_balance_tint', 0.0)
for _k in ('zone_height', 'probe_height'):
    if CFG.get(_k) is None:
        raise SystemExit('vr_config.json needs "%s" or "style": "<analysis_dir>/style.json" (analyze_design.py)' % _k)
BLEND = P(CFG['blend'])                       # the approved final version, e.g. Project_v10.blend
WORK = P(CFG.get('work', 'vr_work'))          # intermediate files (bakes, npy, prep .blend)
SITE = P(CFG.get('site', 'vr_site'))          # the web page that goes online
TEST_SITE = P(CFG.get('test_site', 'vr_site_test'))
DENOISE_PYTHON = CFG.get('denoise_python', 'python3')   # a Python whose bpy has the 4.2-style compositor (see README)
EXTERIOR = CFG.get('exterior_prefix', 'Exterior')     # objects outside the walls (backplate, ground): not lightmapped
GROUND = CFG.get('ground_object')                     # optional far ground plane lit by the sky (مثال من مشروع الشقة: Exterior_Ground_Haze)
FLOOR_Z = CFG.get('floor_z', 0.0)                     # finished floor level of the walkable spaces
GLB = CFG.get('glb', 'model.glb')
for _d in (WORK, SITE):
    os.makedirs(_d, exist_ok=True)


def scene(bpy):
    name = CFG.get('scene')
    return bpy.data.scenes[name] if name else bpy.context.scene
