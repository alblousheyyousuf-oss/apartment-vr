// Noise-adaptive lightmap smoothing. Noise is estimated per texel as the local mean of |raw - denoised| / denoised
// (normal-gated); noisy texels get a wide, permissive bilateral, clean texels a narrow, edge-keeping one.
// usage: lmsmooth2 S raw.f32 dn.f32 nrm.f32 mask.u8 out.f32 nu.f32 sp0 ksp spmax sr0 ksr srmax ndot
#include <stdio.h>
#include <stdlib.h>
#include <math.h>
static void *rd(const char *p, size_t n) { FILE *f = fopen(p, "rb"); void *b = malloc(n); if (!f || fread(b, 1, n, f) != n) { fprintf(stderr, "read %s\n", p); exit(1); } fclose(f); return b; }
static inline float lum(const float *c) { return 0.2126f * c[0] + 0.7152f * c[1] + 0.0722f * c[2]; }
int main(int c, char **v) {
    int S = atoi(v[1]); size_t N = (size_t)S * S;
    float *raw = rd(v[2], N * 12), *d = rd(v[3], N * 12), *n = rd(v[4], N * 12); unsigned char *m = rd(v[5], N);
    float sp0 = atof(v[8]), ksp = atof(v[9]), spmax = atof(v[10]), sr0 = atof(v[11]), ksr = atof(v[12]), srmax = atof(v[13]), ND = atof(v[14]);
    float *e = calloc(N, 4), *nu = calloc(N, 4), *L = malloc(N * 4), *o = malloc(N * 12), *un = malloc(N * 12);
    for (size_t i = 0; i < N; i++) {
        float x = n[i*3], y = n[i*3+1], z = n[i*3+2], l = sqrtf(x*x + y*y + z*z);
        if (l > 0.5f) { un[i*3] = x / l; un[i*3+1] = y / l; un[i*3+2] = z / l; } else { un[i*3] = un[i*3+1] = un[i*3+2] = 0; }
        float yd = lum(d + i*3), yr = lum(raw + i*3);
        L[i] = log2f(yd > 1e-4f ? yd : 1e-4f);
        float r = fabsf(yr - yd) / (yd > 1e-3f ? yd : 1e-3f); e[i] = r > 4 ? 4 : r;
    }
    const int NR = 5;
    #pragma omp parallel for schedule(dynamic, 16)
    for (int y = 0; y < S; y++) for (int x = 0; x < S; x++) {
        size_t i = (size_t)y * S + x; if (!m[i]) continue;
        float s = 0, w = 0;
        for (int dy = -NR; dy <= NR; dy++) { int yy = y + dy; if (yy < 0 || yy >= S) continue;
            for (int dx = -NR; dx <= NR; dx++) { int xx = x + dx; if (xx < 0 || xx >= S) continue; size_t j = (size_t)yy * S + xx;
                if (!m[j] || un[i*3]*un[j*3] + un[i*3+1]*un[j*3+1] + un[i*3+2]*un[j*3+2] < ND) continue; s += e[j]; w += 1; } }
        nu[i] = w > 0 ? s / w : e[i];
    }
    #pragma omp parallel for schedule(dynamic, 8)
    for (int y = 0; y < S; y++) for (int x = 0; x < S; x++) {
        size_t i = (size_t)y * S + x;
        float a0 = d[i*3], a1 = d[i*3+1], a2 = d[i*3+2], W = 1;
        if (!m[i] || (un[i*3] == 0 && un[i*3+1] == 0 && un[i*3+2] == 0)) { o[i*3] = a0; o[i*3+1] = a1; o[i*3+2] = a2; continue; }
        float t = nu[i] > 1 ? 1 : nu[i];
        float SP = sp0 + ksp * t; if (SP > spmax) SP = spmax;
        float SR = sr0 + ksr * nu[i]; if (SR > srmax) SR = srmax;
        int R = (int)ceilf(2.5f * SP); if (R > 30) R = 30;
        float ks = -1.0f / (2 * SP * SP), kr = -1.0f / (2 * SR * SR), l = L[i];
        for (int dy = -R; dy <= R; dy++) { int yy = y + dy; if (yy < 0 || yy >= S) continue;
            for (int dx = -R; dx <= R; dx++) { int xx = x + dx; if (xx < 0 || xx >= S || (dx == 0 && dy == 0)) continue;
                size_t j = (size_t)yy * S + xx; if (!m[j]) continue;
                if (un[i*3]*un[j*3] + un[i*3+1]*un[j*3+1] + un[i*3+2]*un[j*3+2] < ND) continue;
                float de = L[j] - l, w = expf(ks * (dx*dx + dy*dy) + kr * de * de);
                a0 += w * d[j*3]; a1 += w * d[j*3+1]; a2 += w * d[j*3+2]; W += w; } }
        o[i*3] = a0 / W; o[i*3+1] = a1 / W; o[i*3+2] = a2 / W;
    }
    FILE *f = fopen(v[6], "wb"); fwrite(o, 4, N * 3, f); fclose(f);
    f = fopen(v[7], "wb"); fwrite(nu, 4, N, f); fclose(f);
    return 0;
}
