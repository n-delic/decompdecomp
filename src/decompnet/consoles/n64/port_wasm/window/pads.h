/*
 * Gamepads as console controllers: which console button each gamepad button presses, and which port each gamepad is.
 * Header-only and standard library only (a test compiles it alone, tests/test_port_controllers.py); sdl.c feeds it
 * what SDL says is held, web/pads.js does the same with the browser's Gamepad API.
 *
 * Buttons are named as SDL's gamepads and the browser's "standard" layout both name them, so one mapping serves both.
 * Pads SDL does not know get their mapping from a gamecontrollerdb.txt (SDL_AddGamepadMappingsFromFile, sdl.c).
 */
#pragma once

#include <stdint.h>

/* the sources, in the order of the settings rows' values after "DEFAULT" (port/wasm/options.py PAD_SOURCES) */
enum { PD_SOUTH, PD_EAST, PD_WEST, PD_NORTH, PD_LSHOULDER, PD_RSHOULDER, PD_LTRIGGER, PD_RTRIGGER, PD_START, PD_LSTICK,
       PD_RSTICK, PD_SOURCES };
/* the console buttons a row remaps, in the order of the pad_* rows */
enum { PT_A, PT_B, PT_Z, PT_L, PT_R, PT_START, PT_TARGETS };

static const uint16_t pd_bits[PT_TARGETS] = {0x8000, 0x4000, 0x2000, 0x0020, 0x0010, 0x1000};
/* the port's own layout: A on the bottom face button, B on the other three, Z on either trigger, L and R the shoulders */
static const uint16_t pd_default[PT_TARGETS] = {
    1u << PD_SOUTH, 1u << PD_EAST | 1u << PD_WEST | 1u << PD_NORTH, 1u << PD_LTRIGGER | 1u << PD_RTRIGGER,
    1u << PD_LSHOULDER, 1u << PD_RSHOULDER, 1u << PD_START};

/* The console buttons (A, B, Z, L, R, Start) a set of held gamepad buttons presses. `held` has a bit per source;
   `choice[t]` is a row's chosen value: 0 is "DEFAULT", n is source n-1. */
static uint16_t pd_map(uint16_t held, const int *choice) {
    uint16_t out = 0;
    for (int t = 0; t < PT_TARGETS; t++) {
        uint16_t sources = choice[t] > 0 && choice[t] <= PD_SOURCES ? (uint16_t)(1u << (choice[t] - 1)) : pd_default[t];
        if (held & sources) out |= pd_bits[t];
    }
    return out;
}

/* Which port a newly connected gamepad takes: the first free one below `players` (0 to 4), or -1 when all are taken. */
static int pd_slot(const int *taken, int players) {
    for (int i = 0; i < 4 && i < players; i++)
        if (!taken[i]) return i;
    return -1;
}
