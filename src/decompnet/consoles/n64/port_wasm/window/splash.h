/*
 * The port's splash screen (the port option "Splash screen", port/wasm/splash.py): the picture an export carries, read by
 * the window build. A `splash.bin` is a 16-byte header then the raw pixels of a 4:3 card, so no image decoder is needed:
 *   "DDSP", u32 mode (1: before the game starts, 2: over the game's boot logos), u32 length in tenths of a second,
 *   u32 reserved, then 640 x 480 RGBA bytes. All numbers little-endian.
 * Header-only and standard library only, so a test compiles it alone (tests/test_port_splash.py).
 */
#pragma once

#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

enum { SP_NONE, SP_BEFORE, SP_INSTEAD };
#define SP_W 640
#define SP_H 480

typedef struct { int mode; unsigned tenths; uint8_t *rgba; } PortSplash;

static unsigned sp_u32(const uint8_t *p) { return (unsigned)p[0] | (unsigned)p[1] << 8 | (unsigned)p[2] << 16 | (unsigned)p[3] << 24; }

/* Read a splash file; 1 and `s` filled (its pixels malloc'ed), or 0 with nothing kept: no file, a file that is not one of
   these, a mode or length it doesn't know, or the wrong size. A splash of more than a minute is not one. */
static int sp_load(const char *path, PortSplash *s) {
    FILE *f = path && *path ? fopen(path, "rb") : NULL;
    uint8_t head[16];
    if (!f) return 0;
    size_t size = (size_t)SP_W * SP_H * 4;
    uint8_t *pixels = malloc(size);
    int ok = pixels && fread(head, 1, 16, f) == 16 && !memcmp(head, "DDSP", 4) &&
             (sp_u32(head + 4) == SP_BEFORE || sp_u32(head + 4) == SP_INSTEAD) && sp_u32(head + 8) >= 1 && sp_u32(head + 8) <= 600 &&
             fread(pixels, 1, size, f) == size && fgetc(f) == EOF;
    fclose(f);
    if (!ok) { free(pixels); return 0; }
    s->mode = (int)sp_u32(head + 4);
    s->tenths = sp_u32(head + 8);
    s->rgba = pixels;
    return 1;
}
