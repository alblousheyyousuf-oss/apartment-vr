"""Assemble storyboard sheets (first / middle / last still per shot, Arabic labels) from storyboard.py output.

    python3 compose_storyboard.py <stills_dir> <out.jpg> <shots.json> [--title "ستوري بورد"] [--vertical]

shots.json: {"ANIM_01": ["المدخل", "Dolly In 1.5 m · 24 mm"], ...} in the order to show. Needs Pillow with
libraqm for Arabic shaping (the default Linux wheels have it).
"""
import json
import os
import sys

from PIL import Image, ImageDraw, ImageFont

a = sys.argv[1:]
SB, OUT, INFO = a[0], a[1], json.load(open(a[2]))
TITLE = a[a.index('--title') + 1] if '--title' in a else 'ستوري بورد الأنيميشن'
VERTICAL = '--vertical' in a
FONTS = ['/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf', '/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf']


def font(sz, bold=False):
    try:
        return ImageFont.truetype(FONTS[1 if bold else 0], sz, layout_engine=ImageFont.Layout.RAQM)
    except Exception:
        return ImageFont.load_default()


def frames_of(cam):
    fs = sorted(f for f in os.listdir(SB) if f.startswith(cam + '_') and len(f) > len(cam) + 2 and f[len(cam) + 1] in 'abc' and f[len(cam) + 2] == '_')
    return [os.path.join(SB, f) for f in fs]


def rtl(d, xr, y, s, f, fill):
    bb = d.textbbox((0, 0), s, font=f, direction='rtl', language='ar')
    d.text((xr - (bb[2] - bb[0]) - bb[0], y - bb[1]), s, font=f, fill=fill, direction='rtl', language='ar')


cams = [c for c in INFO if frames_of(c)]
first = Image.open(frames_of(cams[0])[0])
tw, th = first.size
LW, G, HD = 300, 10, 96
W = LW + 3 * tw + 4 * G
H = HD + len(cams) * (th + G) + G
img = Image.new('RGB', (W, H), (243, 241, 237))
d = ImageDraw.Draw(img)
rtl(d, W - 24, 22, TITLE, font(30, True), (40, 38, 36))
d.text((24, 62), 'first / middle / last frame  ·  low-res preview', font=font(15), fill=(110, 108, 104))
y = HD
for cam in cams:
    name, move = (INFO[cam] + ['', ''])[:2]
    files = frames_of(cam)
    rng = [int(os.path.splitext(f)[0].split('_')[-1]) for f in files]
    d.rounded_rectangle((G, y, LW - 4, y + th), 8, fill=(40, 38, 36))
    d.text((G + 14, y + 12), cam, font=font(21, True), fill=(250, 248, 244))
    rtl(d, LW - 18, y + 48, name, font(17, True), (250, 248, 244))
    d.text((G + 14, y + 86), move, font=font(14), fill=(214, 210, 204))
    if rng:
        d.text((G + 14, y + 110), 'frames %d-%d' % (rng[0], rng[-1]), font=font(14), fill=(214, 210, 204))
    for k, fp in enumerate(files[:3]):
        img.paste(Image.open(fp).convert('RGB').resize((tw, th)), (LW + G + k * (tw + G), y))
        d.text((LW + G + k * (tw + G) + 6, y + 4), 'f%d' % rng[k], font=font(12, True), fill=(255, 255, 255))
    y += th + G
img.save(OUT, quality=88)
print('OUT', OUT, img.size)
