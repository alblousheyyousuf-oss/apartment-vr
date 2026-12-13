"""Zip the VR site, ready to upload to any HTTPS static host (GitHub Pages, Netlify, ...).

    python3 package_vr.py [out.zip] [folder_name_inside_zip]

Adds .nojekyll so GitHub Pages serves every file as is.
"""
import os
import sys
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from vr_config import CFG, SITE, BASE  # noqa: E402

OUT = sys.argv[1] if len(sys.argv) > 1 else os.path.join(BASE, CFG.get('package', 'Project_VR_Quest3.zip'))
FOLDER = sys.argv[2] if len(sys.argv) > 2 else CFG.get('repo', 'project-vr')
with zipfile.ZipFile(OUT, 'w', zipfile.ZIP_DEFLATED, compresslevel=6) as z:
    for root, _, files in os.walk(SITE):
        for f in sorted(files):
            p = os.path.join(root, f)
            z.write(p, FOLDER + '/' + os.path.relpath(p, SITE))
    z.writestr(FOLDER + '/.nojekyll', '')
print(OUT, os.path.getsize(OUT) // 1024 // 1024, 'MB')
