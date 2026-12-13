"""Load the VR viewer in headless Chrome (software WebGL), screenshot spots, print renderer stats.
    python3 test_viewer.py [spot indices...]
"""
import os
import asyncio
import subprocess
import sys
import time

from playwright.async_api import async_playwright

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
from vr_config import TEST_SITE as SITE, WORK
OUT = WORK + '/shots'
os.makedirs(OUT, exist_ok=True)
import json as _json
spots = [int(x) for x in sys.argv[1:]] or list(range(len(_json.load(open(os.path.join(SITE, 'scene.json')))['spots'])))


async def main():
    import os
    os.makedirs(OUT, exist_ok=True)
    srv = subprocess.Popen([sys.executable, '-m', 'http.server', '8765', '--bind', '127.0.0.1'], cwd=SITE,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(1)
    try:
        async with async_playwright() as p:
            b = await p.chromium.launch(executable_path='/usr/bin/google-chrome', headless=True,
                                        args=['--use-angle=swiftshader', '--enable-unsafe-swiftshader',
                                              '--ignore-gpu-blocklist', '--enable-webgl'])
            page = await b.new_page(viewport={'width': 960, 'height': 540})
            logs = []
            page.on('console', lambda m: logs.append('%s: %s' % (m.type, m.text)))
            page.on('pageerror', lambda e: logs.append('PAGEERROR: %s' % e))
            t = time.time()
            await page.goto('http://127.0.0.1:8765/index.html?spot=%d' % spots[0])
            ok = False
            for _ in range(int(sys.argv[0] and 300 / 3)):
                if await page.evaluate('window.__ready === true'):
                    ok = True
                    break
                if any('PAGEERROR' in l or 'rror' in l and 'favicon' not in l and '404' not in l for l in logs):
                    break
                await page.wait_for_timeout(3000)
            if not ok:
                print('NOT READY')
                for l in logs[-30:]:
                    print(' ', l)
                await page.screenshot(path=OUT + '/fail.png')
                return
            print('ready in %.0fs' % (time.time() - t))
            await page.evaluate("document.getElementById('ui').style.display='none'")
            for i in spots:
                await page.evaluate('__goSpot(%d)' % i)
                await page.wait_for_timeout(400)
                await page.screenshot(path=OUT + '/spot%02d.png' % i)
                print('spot', i, await page.evaluate('JSON.stringify(__info())'))
            for l in logs[-15:]:
                print(' ', l)
            await b.close()
    finally:
        srv.terminate()


asyncio.run(main())
