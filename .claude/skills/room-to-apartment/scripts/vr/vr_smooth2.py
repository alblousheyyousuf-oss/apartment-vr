"""Noise-adaptive smoothing of the denoised lightmaps (C kernel csrc/lmsmooth2), then rewrite the HDRs.
python3 vr_smooth2.py <atlas> [sp0 ksp spmax sr0 ksr srmax ndot] [--out=dir]"""
import sys, os, time, subprocess, importlib.util, numpy as np
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from vr_config import WORK, SITE
args = [a for a in sys.argv[1:] if not a.startswith('--')]
outdir = next((a[6:] for a in sys.argv[1:] if a.startswith('--out=')), SITE)
g = int(args[0]); P = args[1:8] if len(args) >= 8 else ['2.5', '9', '11', '0.3', '1.0', '1.6', '0.97']
t = time.time()
d = np.load(WORK + '/lm%d_dn.npy' % g); a = np.load(WORK + '/lm%d_dil.npy' % g); n = np.load(WORK + '/lm%d_nrm.npy' % g)
S = d.shape[0]; m = a[..., 3] > 0
dn = np.ascontiguousarray(np.maximum(d[..., :3], 0), np.float32)
np.ascontiguousarray(np.maximum(a[..., :3], 0), np.float32).tofile('/tmp/lm_raw.f32'); dn.tofile('/tmp/lm_dn.f32')
np.ascontiguousarray(n[..., :3], np.float32).tofile('/tmp/lm_nrm.f32'); m.astype(np.uint8).tofile('/tmp/lm_mask.u8')
subprocess.run([HERE + '/csrc/lmsmooth2', str(S), '/tmp/lm_raw.f32', '/tmp/lm_dn.f32', '/tmp/lm_nrm.f32', '/tmp/lm_mask.u8',
                '/tmp/lm_out.f32', '/tmp/lm_nu.f32'] + P, check=True)
o = np.fromfile('/tmp/lm_out.f32', np.float32).reshape(S, S, 3); nu = np.fromfile('/tmp/lm_nu.f32', np.float32).reshape(S, S)
out = np.where(m[..., None], o, a[..., :3])
np.save(WORK + '/lm%d_nu.npy' % g, nu)
spec = importlib.util.spec_from_file_location('hdr_io', HERE + '/hdr_io.py'); io = importlib.util.module_from_spec(spec); spec.loader.exec_module(io)
io.write_hdr(outdir + '/lm%d.hdr' % g, out[::-1])
chk = io.read_hdr(outdir + '/lm%d.hdr' % g)[::-1]
print('atlas %d adaptive smooth %s in %.1fs; noise p10/50/90 %s; mean %s -> %s, hdr err %.4f' % (
    g, P, time.time() - t, np.percentile(nu[m], [10, 50, 90]).round(2), dn[m].mean(0).round(4), out[m].mean(0).round(4),
    np.abs(chk[m] - out[m]).max() / out[m].max()))
