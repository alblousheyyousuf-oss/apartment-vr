"""Viewer vs Cycles: put the viewer camera at each still camera (same lens, exposure, white balance),
screenshot at 640x360 and lay it beside the Cycles reference of the same scene state."""
import os
import asyncio
import json
import subprocess
import sys
import time

from PIL import Image, ImageDraw
from playwright.async_api import async_playwright

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
from vr_config import TEST_SITE as SITE, WORK
SHOTS = WORK + '/shots'
os.makedirs(SHOTS, exist_ok=True)
cams = json.load(open(WORK + '/cams.json'))


async def main():
    srv = subprocess.Popen([sys.executable, '-m', 'http.server', '8766', '--bind', '127.0.0.1'], cwd=SITE,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(1)
    try:
        async with async_playwright() as p:
            b = await p.chromium.launch(executable_path='/usr/bin/google-chrome', headless=True,
                                        args=['--use-angle=swiftshader', '--enable-unsafe-swiftshader',
                                              '--ignore-gpu-blocklist'])
            page = await b.new_page(viewport={'width': 640, 'height': 360})
            logs = []
            page.on('console', lambda m: logs.append(m.text))
            page.on('pageerror', lambda e: logs.append('PAGEERROR %s' % e))
            await page.goto('http://127.0.0.1:8766/index.html')
            for _ in range(100):
                if await page.evaluate('window.__ready === true'):
                    break
                if any('PAGEERROR' in l for l in logs):
                    print('\n'.join(logs[-10:]))
                    return
                await page.wait_for_timeout(3000)
            await page.evaluate("document.getElementById('ui').style.display='none'")
            for name, c in cams.items():
                await page.evaluate('__setCam(%s, %s, %f, %f, %d)' % (json.dumps(c['p']), json.dumps(c['q']), c['fov'],
                                                                      c['exp'], c['wb']))
                await page.wait_for_timeout(500)
                await page.screenshot(path=SHOTS + '/vr_%s.png' % name)
                print('shot', name)
            await b.close()
    finally:
        srv.terminate()
    rows = [n for n in cams]
    W, H = 640, 360
    sheet = Image.new('RGB', (W * 2 + 30, (H + 26) * len(rows) + 30), (20, 20, 20))
    d = ImageDraw.Draw(sheet)
    d.text((10, 8), 'Cycles render (Blender 5.3)', fill=(230, 230, 230))
    d.text((W + 30, 8), 'Quest viewer (baked lighting, same camera)', fill=(230, 230, 230))
    for i, n in enumerate(rows):
        y = 30 + i * (H + 26)
        try:
            sheet.paste(Image.open(SHOTS + '/ref_%s.png' % n).convert('RGB').resize((W, H)), (10, y))
        except FileNotFoundError:
            pass
        sheet.paste(Image.open(SHOTS + '/vr_%s.png' % n).convert('RGB'), (W + 20, y))
        d.text((10, y + H + 5), n, fill=(200, 200, 200))
    sheet.save(SHOTS + '/compare.jpg', quality=88)
    print('sheet saved')


asyncio.run(main())
