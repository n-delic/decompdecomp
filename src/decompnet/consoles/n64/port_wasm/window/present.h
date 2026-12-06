/*
 * When the window shows the game at the screen's rate instead of the console's (the port option "60 fps",
 * port/wasm/options.py): how far between the game's last two frames a picture drawn now should be, and when the next
 * picture is due. Header-only and standard library only, so a test compiles it alone (tests/test_n64_port_present.py).
 *
 * The game still runs at the console's retrace; only what is drawn on the screen between two of its frames changes.
 * A frame is drawn one game frame behind (its picture at `now` lies between the previous frame and the newest one),
 * so nothing is guessed about what the game will do next and the game's input is never delayed beyond that frame.
 */
#pragma once

#include <stdint.h>

/* The newest frame's weight, 0 to 255, in a picture drawn at `now` (nanoseconds) when the previous frame arrived at
   `prev_at` and the newest at `cur_at`. It reaches 255 as the next frame is due, one frame period after the newest, and
   stays there if the game is late (a held picture, never one that goes past it). No previous frame, or two arriving at
   once: the newest alone. */
static int pr_weight(uint64_t now, uint64_t prev_at, uint64_t cur_at) {
    if (!prev_at || cur_at <= prev_at) return 255;
    uint64_t period = cur_at - prev_at;
    if (now <= cur_at) return 0;
    uint64_t since = now - cur_at;
    if (since >= period) return 255;
    return (int)(since * 255 / period);
}

/* Whether a picture is due: `interval` ns after the last one shown. */
static int pr_due(uint64_t now, uint64_t last, uint64_t interval) {
    return !last || now - last >= interval;
}

/* The interval between pictures for a target rate in hertz (the screen's, or 60 when it is not known). */
static uint64_t pr_interval(int hz) {
    return 1000000000ULL / (uint64_t)(hz >= 24 && hz <= 360 ? hz : 60);
}
