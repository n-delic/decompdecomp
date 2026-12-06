/*
 * How the window lays the picture out (the port options "aspect ratio", port/wasm/options.py): the size SDL's renderer
 * should treat as the whole screen and how the picture fills the window, and where the settings menu's 4:3 panel goes
 * inside it. Header-only and standard library only, so a test compiles it alone (tests/test_port_graphics.py).
 *
 * The console's picture is 4:3. "4:3" keeps it so, with bars at the sides of a wider window; "16:9" stretches it to a
 * 16:9 shape (nothing is added to the picture: the game does not draw more of the world), with bars only where the
 * window is not 16:9; "FILL" stretches it over the whole window.
 */
#pragma once

enum { VW_4_3, VW_16_9, VW_FILL };
enum { VW_STRETCH = 1, VW_LETTERBOX = 2 }; /* SDL_RendererLogicalPresentation's values */

/* The logical size and presentation mode for an aspect choice (an unknown one is the console's 4:3). */
static void vw_logical(int aspect, int *w, int *h, int *mode) {
    *w = 640; *h = 480; *mode = VW_LETTERBOX;
    if (aspect == VW_16_9) *w = 854;
    else if (aspect == VW_FILL) *mode = VW_STRETCH;
}

/* Where the menu's 4:3 picture (640 x 480) sits in that logical size: centred, so it isn't stretched with the game. */
static void vw_menu(int aspect, float *x, float *y, float *w, float *h) {
    int lw, lh, mode;
    vw_logical(aspect, &lw, &lh, &mode);
    *w = 640; *h = 480;
    *x = (float)(lw - 640) / 2; *y = (float)(lh - 480) / 2;
    if (mode == VW_STRETCH) { *x = 0; *y = 0; }
}
