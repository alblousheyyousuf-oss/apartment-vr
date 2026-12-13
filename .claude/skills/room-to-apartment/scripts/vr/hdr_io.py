import numpy as np, os

def _rle(row):
    out = bytearray()
    n = len(row)
    cut = np.flatnonzero(np.diff(row)) + 1
    starts = np.concatenate([[0], cut]); lens = np.diff(np.concatenate([starts, [n]]))
    lit = bytearray()

    def flush():
        i = 0
        while i < len(lit):
            chunk = lit[i:i + 128]
            out.append(len(chunk)); out.extend(chunk); i += 128
        lit.clear()
    for st, ln in zip(starts.tolist(), lens.tolist()):
        v = int(row[st])
        if ln >= 4:
            flush()
            while ln > 0:
                k = min(ln, 127); out.append(128 + k); out.append(v); ln -= k
        else:
            lit.extend([v] * ln)
    flush()
    return bytes(out)


def write_hdr(path, rgb):
    """rgb: float (H, W, 3) scene-linear, row 0 = top. Writes Radiance RGBE with RLE, values untouched."""
    H, W = rgb.shape[:2]
    rgb = np.maximum(rgb.astype(np.float64), 0)
    m = rgb.max(-1)
    mant, ex = np.frexp(m)
    ok = m > 1e-32
    scale = np.where(ok, mant * 256.0 / np.where(ok, m, 1), 0)
    q = np.zeros((H, W, 4), np.uint8)
    q[..., :3] = np.clip(np.floor(rgb * scale[..., None]), 0, 255)
    q[..., 3] = np.where(ok, ex + 128, 0)
    parts = [b'#?RADIANCE\nFORMAT=32-bit_rle_rgbe\n\n-Y %d +X %d\n' % (H, W)]
    hdr = bytes([2, 2, W >> 8, W & 255])
    for y in range(H):
        parts.append(hdr)
        for c in range(4):
            parts.append(_rle(q[y, :, c]))
    open(path, 'wb').write(b''.join(parts))


def read_hdr(path):
    data = open(path, 'rb').read()
    i = data.index(b'\n\n') + 2
    j = data.index(b'\n', i)
    _, H, _, W = data[i:j].split(); H, W = int(H), int(W)
    p = j + 1
    q = np.zeros((H, W, 4), np.uint8)
    for y in range(H):
        p += 4
        for c in range(4):
            x = 0
            while x < W:
                n = data[p]; p += 1
                if n > 128:
                    q[y, x:x + n - 128, c] = data[p]; p += 1; x += n - 128
                else:
                    q[y, x:x + n, c] = np.frombuffer(data[p:p + n], np.uint8); p += n; x += n
    e = q[..., 3].astype(np.int32)
    f = np.where(e > 0, np.ldexp(1.0, e - 136), 0)
    return q[..., :3] * f[..., None]


