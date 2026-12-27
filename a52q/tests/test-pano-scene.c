// SPDX-License-Identifier: GPL-3.0-or-later
// Sample a textured virtual cylinder with a rotating pinhole camera.
#include <math.h>
#include <stdint.h>

static int value(int x, int y)
{
    uint32_t v = (uint32_t)(x + 32768)*2654435761u ^ (uint32_t)(y + 32768)*2246822519u;
    v ^= v >> 15;
    v *= 3266489917u;
    return v >> 24;
}

static double texture(int x, int y, int tile)
{
    x += 32768; y += 32768;
    int i = x/tile, j = y/tile;
    double a = (x%tile)/(double)tile, b = (y%tile)/(double)tile;
    return (1-b)*((1-a)*value(i,j) + a*value(i+1,j)) +
           b*((1-a)*value(i,j+1) + a*value(i+1,j+1));
}

void scene(uint8_t *dst, int x, int y, int brightness, int width, int height, int project)
{
    for (int u = 0; u < width; u++) {
        double a = atan((u-539.5)/1448.);
        int col = x + (project ? (int)lround(a*1448+511.5) : u);
        double scale = cos(a);
        for (int v = 0; v < height; v++) {
            int row = y + (project ? (int)lround((v-959.5)*scale+879.5) : v);
            int luma = 24 + brightness + (int)(.48*texture(col,row,32) + .28*texture(col,row,11));
            uint8_t *p = dst + 3*(v*width+u);
            p[0] = luma+5; p[1] = luma; p[2] = luma-8;
        }
    }
}
