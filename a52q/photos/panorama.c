// SPDX-License-Identifier: GPL-3.0-or-later
// Main camera held upright. All units except matcher offsets are RGB pixels.
#include <math.h>
#include <stdint.h>
#include <stdlib.h>

enum { W = 1080, H = 1920, CW = 1024, CH = 1760, S = 8, X = CW/S, Y = CH/S };
static const double f = 1448.0;

static inline int gray(const uint8_t *p)
{
    return (p[0] + 2*p[1] + p[2])/4;
}

// Inverse cylindrical projection. CW and CH keep the four corners in bounds.
static void ray(int x, double *col, double *scale)
{
    double a = (x + .5 - CW/2)/f;
    *col = W/2 - .5 + f*tan(a);
    *scale = 1/cos(a);
}

void pano_thumb(const uint8_t *rgb, uint8_t *out)
{
    for (int i = 0; i < X; i++) {
        double col, scale;
        ray(i*S + S/2, &col, &scale);
        for (int j = 0; j < Y; j++) {
            int y = H/2 + lround((j*S + S/2 - CH/2)*scale);
            const uint8_t *p = rgb + 3*(y*W + lround(col));
            int sum = 0;
            for (int v = -3; v <= 3; v += 2)
                for (int u = -3; u <= 3; u += 2)
                    sum += gray(p + 3*(v*W+u));
            out[j*X+i] = (sum + 8)/16;
        }
    }
}

// Compare intensities in four independent bands. Prevent a moving object
// or a single edge from choosing a shift for the whole scene.
static double score(const uint8_t *a, const uint8_t *b, int dx, int dy, int step)
{
    double total = 0;
    int good = 0;
    for (int part = 0; part < 4; part++) {
        double aa = 0, bb = 0, ab = 0, sa = 0, sb = 0;
        int n = 0;
        for (int j = 14 + part*48; j < 14 + (part+1)*48; j += step) {
            for (int i = 3 + (dx > 0 ? dx : 0); i < X-3 + (dx < 0 ? dx : 0); i += step) {
                int l = a[j*X+i], r = b[(j-dy)*X+i-dx];
                aa += l*l; bb += r*r; ab += l*r; sa += l; sb += r;
                n++;
            }
        }
        aa -= sa*sa/n;
        bb -= sb*sb/n;
        if (aa < n*25 || bb < n*25)
            continue;
        double corr = (ab - sa*sb/n)/sqrt(aa*bb);
        total += corr;
        good += corr > .68;
    }
    return good >= 3 ? total/4 : -1;
}

// Reject competing alignments, including regularly repeated textures.
int pano_shift(const uint8_t *a, const uint8_t *b, int *xy)
{
    enum { MX = 76, MY = 13 };
    double scores[2*MY+1][2*MX+1], peak = -1;
    int x = 0, y = 0;
    for (int j = -MY; j <= MY; j++)
        for (int i = -MX; i <= MX; i++) {
            double q = score(a,b,i,j,6);
            scores[j+MY][i+MX] = q;
            if (q > peak) {
                peak = q; x = i; y = j;
            }
        }
    if (peak < .68)
        return 0;
    for (int j = -MY; j <= MY; j++)
        for (int i = -MX; i <= MX; i++)
            if ((abs(i-x) > 3 || abs(j-y) > 3) && scores[j+MY][i+MX] > peak-.035)
                return 0;
    if (score(a,b,x,y,1) < .7)
        return 0;
    xy[0] = x*S;
    xy[1] = y*S;
    return 1;
}

// Refine at full resolution near the centre of the overlap.
void pano_refine(const uint8_t *a, const uint8_t *b, int *xy)
{
    int sx = xy[0], sy = xy[1];
    if (sx < -608 || sx > 608 || sy < -104 || sy > 104)
        return;
    double best = 1e30;
    for (int dy = sy-5; dy <= sy+5; dy++)
        for (int dx = sx-5; dx <= sx+5; dx++) {
            double loss = 0;
            for (int i = (CW+sx)/2-144; i < (CW+sx)/2+144; i += 9) {
                double ca, cb, za, zb;
                ray(i,&ca,&za);
                ray(i-dx,&cb,&zb);
                for (int j = -640; j < 640; j += 13) {
                    const uint8_t *p = a + 3*((H/2+lround(j*za))*W + lround(ca));
                    const uint8_t *q = b + 3*((H/2+lround((j-dy)*zb))*W + lround(cb));
                    int e = abs(gray(p) - gray(q));
                    loss += e < 40 ? e : 40;
                }
            }
            if (loss < best) {
                best = loss; xy[0] = dx; xy[1] = dy;
            }
        }
}

// Sources are composited from left to right. Feather a narrow strip
// around the midpoint of each overlap. Limit the effect of parallax.
int pano_draw(const uint8_t *rgb, uint8_t *dst, int w, int h, int x, int top, int overlap)
{
    if (w < CW || w > 10000 || h < 1 || h > CH || top < 0 || top > CH-h ||
        x < 0 || x > w-CW || overlap < 0 || overlap >= CW || (x == 0) != (overlap == 0))
        return 0;
    for (int i = 0; i < CW; i++) {
        int alpha = overlap ? (i-overlap/2)*2 + 128 : 256;
        if (alpha <= 0)
            continue;
        if (alpha > 256)
            alpha = 256;
        double col, scale;
        ray(i,&col,&scale);
        int u = (int)col, tx = (col-u)*256;
        for (int j = 0; j < h; j++) {
            double row = H/2 - .5 + (j+top+.5-CH/2)*scale;
            int v = (int)row, ty = (row-v)*256;
            const uint8_t *p = rgb + 3*(v*W+u);
            uint8_t *d = dst + 3*(j*w+x+i);
            for (int c = 0; c < 3; c++, p++, d++) {
                int upper = p[0]*(256-tx)+p[3]*tx;
                int lower = p[3*W]*(256-tx)+p[3*W+3]*tx;
                int pixel = (upper*(256-ty)+lower*ty+32768)>>16;
                *d = (alpha*pixel + (256-alpha)*(*d) + 128)>>8;
            }
        }
    }
    return 1;
}
