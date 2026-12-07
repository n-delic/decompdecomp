/*
 * PORT_WINDOW=1: the game in a window of its own, through SDL3, in place of live.c's browser view. live.c hands its
 * calls (port_live_*) here when PORT_WINDOW is set and SDL3 opens; otherwise nothing here runs. The exported app "with
 * its own window" (port/wasm/export.py) is the game itself: SDL3 in Contents/Frameworks (toolchains.toml `sdl3`, built
 * for Apple Silicon and Intel Macs), its settings in Contents/Resources/port.env (live.c, port_live_app), and the ROM
 * chosen here, in SDL3's own file dialog (port_sdl_rom), so no script or AppleScript is involved.
 *
 * SDL3 is opened at run time (dlopen), as miyoo/miyoo.c opens SDL 1.2, so building the host needs no SDL and every
 * other build is unchanged. The calls, values and structure offsets below are SDL3's stable ABI (3.2 on);
 * tests/test_n64_port_host.py checks each against the pinned SDL3's headers. PORT_SDL names the library; otherwise
 * the app's Frameworks folder, then the system's.
 *
 * Threads: a Mac lets only the main thread touch a window. The game's threads only leave the newest frame here
 * (port_sdl_frame) and push the sound into SDL3's audio stream, which takes it from any thread; the host's main
 * thread, which keeps the console's 50 Hz retrace, calls port_sdl_pump every retrace to read the keyboard and
 * gamepads, draw the frame and present it.
 *
 * Keys as the browser view's: arrows steer (the stick and the d-pad), X is A, Z (or C) is B, Enter is Start, Space is
 * Z, Q and W are L and R, I/J/K/L are the C buttons; F or F11 is full screen, Escape leaves it. A gamepad works as in
 * the browser (SDL's gamepad layout): the left stick steers, the right stick is the C buttons, the triggers are Z.
 * Tab or F1 (a gamepad's Back button) opens the settings menu (settings.h): full screen, scaling, FPS, volume. It is
 * drawn over the picture by SDL's renderer, or, in the RT64 Metal window, copied over RT64's frame by its adapter
 * (rt64_paint, rt64/adapter.cpp), and its choices are kept in PORT_SETTINGS (settings.ini beside the saves).
 * Closing the window quits (the EEPROM is written as the game writes it, so its saves are kept).
 */
#include <pthread.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "../rt64/adapter.h"
#include "settings.h"
#include "present.h"
#include "view.h"
#include "splash.h"
#include "pads.h"

/* RT64 is loaded only for explicit macOS desktop Play. Keep the ordinary native host free of RT64 links. */
#if defined(__APPLE__)
#include <dlfcn.h>
static const PortRt64 *rt64;
static void *rt64_view;
static void (*destroy_rt64_view)(void *);
static pthread_mutex_t rt64_lock = PTHREAD_MUTEX_INITIALIZER;
static int rt64_menu; /* the menu is painted through RT64's render thread */

static int rt64_paint(uint8_t *rgba, uint32_t w, uint32_t h, PortRt64Rect *rect);

static int open_rt64(void *sdl_lib, void *window, const char *path) {
    void *library = dlopen(path, RTLD_NOW | RTLD_LOCAL);
    const PortRt64 *(*adapter)(void) = library ? dlsym(library, "decompnet_rt64_adapter") : NULL;
    uint32_t (*properties)(void *) = dlsym(sdl_lib, "SDL_GetWindowProperties");
    void *(*pointer)(uint32_t, const char *, void *) = dlsym(sdl_lib, "SDL_GetPointerProperty");
    void *(*create_view)(void *) = dlsym(sdl_lib, "SDL_Metal_CreateView");
    void *(*layer)(void *) = dlsym(sdl_lib, "SDL_Metal_GetLayer");
    destroy_rt64_view = dlsym(sdl_lib, "SDL_Metal_DestroyView");
    const PortRt64 *api = adapter ? adapter() : NULL;
    if (api && api->abi != PORT_RT64_ABI) {
        fprintf(stderr, "This RT64 adapter is for a different version of decompdecomp. Use the bundled adapter or rebuild it.\n");
        dlclose(library);
        return 0;
    }
    if (!api || !api->features || !api->retrace || !api->overlay || !properties || !pointer || !create_view || !layer || !destroy_rt64_view) {
        const char *error = dlerror();
        fprintf(stderr, "Cannot load the RT64 adapter: %s\n", error ? error : "incompatible adapter or SDL3");
        if (library) dlclose(library);
        return 0;
    }
    void *native = pointer(properties(window), "SDL.window.cocoa.window", NULL);
    void *view = native ? create_view(window) : NULL;
    void *metal_layer = view ? layer(view) : NULL;
    api->overlay(rt64_paint); /* before open: it makes the window's layer copyable for the menu's panel */
    if (!metal_layer || !api->open(native, metal_layer)) {
        fprintf(stderr, "Cannot start RT64 in the Metal window\n");
        if (view) destroy_rt64_view(view);
        return 0;
    }
    rt64 = api;
    rt64_view = view;
    rt64_menu = 1;
    return 1;
}

#define RT64_CALL(member, args) do { \
    pthread_mutex_lock(&rt64_lock); \
    if (rt64) rt64->member args; \
    pthread_mutex_unlock(&rt64_lock); \
} while (0)
void port_rt64_task(const uint8_t *ram, uint32_t ucode, uint32_t data, uint32_t list) {
    RT64_CALL(task, (ram, ucode, data, list));
}
void port_rt64_screen(const uint8_t *ram, uint32_t fb) { RT64_CALL(screen, (ram, fb)); }
void port_rt64_mode(const uint32_t *words) { RT64_CALL(mode, (words)); }
void port_rt64_retrace(unsigned field) { RT64_CALL(retrace, (field)); }
void port_rt64_yscale(float scale) { RT64_CALL(yscale, (scale)); }
void port_rt64_features(uint32_t flags) { RT64_CALL(features, (flags)); }
#else
#define rt64_menu 0
void port_rt64_task(const uint8_t *ram, uint32_t ucode, uint32_t data, uint32_t list) {
    (void)ram; (void)ucode; (void)data; (void)list;
}
void port_rt64_screen(const uint8_t *ram, uint32_t fb) { (void)ram; (void)fb; }
void port_rt64_mode(const uint32_t *words) { (void)words; }
void port_rt64_retrace(unsigned field) { (void)field; }
void port_rt64_yscale(float scale) { (void)scale; }
void port_rt64_features(uint32_t flags) { (void)flags; }
#endif

#ifdef _WIN32 /* no SDL3 here yet (ROADMAP.md): PORT_WINDOW falls back to the browser view */
int port_sdl_start(void) { return 0; }
const char *port_sdl_rom(void) { return NULL; }
void port_sdl_pump(void) {}
void port_sdl_tick(void) {}
void port_sdl_frame(const uint8_t *rgb, int w, int h) { (void)rgb; (void)w; (void)h; }
int port_sdl_input(uint16_t *buttons, int8_t *x, int8_t *y) { (void)buttons; (void)x; (void)y; return 0; }
int port_sdl_pad(int i, uint16_t *buttons, int8_t *x, int8_t *y) { (void)i; (void)buttons; (void)x; (void)y; return 0; }
int port_sdl_rumble_ok(int ch) { (void)ch; return 0; }
void port_sdl_rumble(int ch, int on) { (void)ch; (void)on; }
void port_sdl_audio(const int16_t *lr, int frames, int hz) { (void)lr; (void)frames; (void)hz; }
#else
#include <dlfcn.h>
#include "recomp_ui.h"

/* ---------------------------------------------------------------- SDL3's ABI, the parts used */

typedef struct { int format, channels, freq; } SdlAudioSpec;     /* SDL_AudioSpec */
typedef struct { const char *name, *pattern; } SdlFileFilter;    /* SDL_DialogFileFilter */
/* SDL_Event: a 128-byte union whose first field is its type. A key event's scancode is at byte 24 and its repeat
   flag at byte 37; a gamepad device event's joystick id at byte 16. */
typedef union { uint32_t type; uint8_t bytes[128]; } SdlEvent;
enum { EV_KEY_SCANCODE = 24, EV_KEY_REPEAT = 37, EV_PAD_WHICH = 16, EV_PAD_BUTTON = 20 };

enum { SDL_INIT_AUDIO = 0x10, SDL_INIT_VIDEO = 0x20, SDL_INIT_GAMEPAD = 0x2000, SDL_WINDOW_FULLSCREEN = 0x1,
       SDL_WINDOW_RESIZABLE = 0x20, SDL_WINDOW_HIGH_PIXEL_DENSITY = 0x2000, SDL_WINDOW_METAL = 0x20000000, SDL_PIXELFORMAT_RGB24 = 0x17101803, SDL_PIXELFORMAT_RGBA32 = 0x16762004, SDL_BLENDMODE_BLEND = 1,
       SDL_TEXTUREACCESS_STREAMING = 1, SDL_SCALEMODE_NEAREST = 0, SDL_SCALEMODE_LINEAR = 1, SDL_LOGICAL_PRESENTATION_LETTERBOX = 2,
       SDL_EVENT_QUIT = 0x100, SDL_EVENT_KEY_DOWN = 0x300, SDL_EVENT_GAMEPAD_BUTTON_DOWN = 0x651, SDL_EVENT_GAMEPAD_ADDED = 0x653,
       SDL_EVENT_GAMEPAD_REMOVED = 0x654, SDL_AUDIO_S16LE = 0x8010, SDL_MESSAGEBOX_ERROR = 0x10 };
#define SDL_AUDIO_DEVICE_DEFAULT_PLAYBACK 0xFFFFFFFFu
/* scancodes (USB usage ids) */
enum { S_C = 6, S_F = 9, S_I = 12, S_J = 13, S_K = 14, S_L = 15, S_Q = 20, S_W = 26, S_X = 27, S_Z = 29,
       S_RETURN = 40, S_ESCAPE = 41, S_TAB = 43, S_SPACE = 44, S_F1 = 58, S_F11 = 68, S_RIGHT = 79, S_LEFT = 80, S_DOWN = 81, S_UP = 82 };
/* gamepad buttons and axes */
enum { G_SOUTH, G_EAST, G_WEST, G_NORTH, G_BACK, G_GUIDE, G_START, G_LSTICK, G_RSTICK, G_LSHOULDER, G_RSHOULDER,
       G_UP, G_DOWN, G_LEFT, G_RIGHT };
enum { A_LX, A_LY, A_RX, A_RY, A_LTRIGGER, A_RTRIGGER };

typedef void (*DialogCallback)(void *userdata, const char *const *files, int filter);

static struct {
    bool (*Init)(uint32_t); /* bool, as SDL3 returns it: only its low byte is defined */
    bool (*SetHint)(const char *, const char *);
    void *(*CreateWindow)(const char *, int, int, uint64_t);
    bool (*SetWindowTitle)(void *, const char *);
    bool (*RaiseWindow)(void *);
    uint64_t (*GetTicksNS)(void);
    void *(*CreateRenderer)(void *, const char *);
    bool (*SetRenderLogicalPresentation)(void *, int, int, int);
    bool (*SetRenderVSync)(void *, int);
    void *(*CreateTexture)(void *, uint32_t, int, int, int);
    bool (*SetTextureScaleMode)(void *, int);
    bool (*SetTextureBlendMode)(void *, uint32_t);
    bool (*SetTextureAlphaMod)(void *, uint8_t);
    void (*DestroyTexture)(void *);
    bool (*UpdateTexture)(void *, const void *, const void *, int);
    bool (*SetRenderDrawColor)(void *, uint8_t, uint8_t, uint8_t, uint8_t);
    bool (*RenderClear)(void *);
    bool (*RenderTexture)(void *, void *, const void *, const void *);
    bool (*RenderPresent)(void *);
    bool (*PollEvent)(SdlEvent *);
    bool (*WaitEventTimeout)(SdlEvent *, int32_t);
    const uint8_t *(*GetKeyboardState)(int *);
    uint64_t (*GetWindowFlags)(void *);
    bool (*SetWindowFullscreen)(void *, bool);
    void *(*OpenGamepad)(uint32_t);
    bool (*RumbleGamepad)(void *, uint16_t, uint16_t, uint32_t); /* optional: older SDL3 builds may lack it */
    int (*AddGamepadMappingsFromFile)(const char *);
    void (*CloseGamepad)(void *);
    uint32_t (*GetGamepadID)(void *);
    bool (*GetGamepadButton)(void *, int);
    int16_t (*GetGamepadAxis)(void *, int);
    void *(*OpenAudioDeviceStream)(uint32_t, const SdlAudioSpec *, void *, void *);
    bool (*ResumeAudioStreamDevice)(void *);
    bool (*PutAudioStreamData)(void *, const void *, int);
    int (*GetAudioStreamQueued)(void *);
    bool (*ClearAudioStream)(void *);
    void (*DestroyAudioStream)(void *);
    void (*ShowOpenFileDialog)(DialogCallback, void *, void *, const SdlFileFilter *, int, const char *, bool);
    bool (*ShowSimpleMessageBox)(uint32_t, const char *, const char *, void *);
    void (*Quit)(void);
    const char *(*GetError)(void);
} sdl;

#ifdef __APPLE__
static void *sdl_library;
#endif

static int load_sdl(void) {
    const char *names[] = {getenv("PORT_SDL"),
#ifdef __APPLE__
                           "@executable_path/../Frameworks/libSDL3.0.dylib", "libSDL3.0.dylib",
#else
                           "libSDL3.so.0", "libSDL3.so",
#endif
                           NULL};
    void *lib = NULL;
    for (unsigned i = 0; !lib && i < sizeof names / sizeof *names; i++)
        if (names[i]) lib = dlopen(names[i], RTLD_NOW | RTLD_LOCAL);
    if (!lib) return 0;
#define SYM(name) if (!(*(void **)&sdl.name = dlsym(lib, "SDL_" #name))) return 0
    SYM(SetWindowTitle); SYM(RaiseWindow); SYM(GetTicksNS);
    SYM(Init); SYM(SetHint); SYM(CreateWindow); SYM(CreateRenderer); SYM(SetRenderLogicalPresentation); SYM(SetRenderVSync);
    SYM(CreateTexture); SYM(SetTextureScaleMode); SYM(SetTextureBlendMode); SYM(SetTextureAlphaMod); SYM(DestroyTexture); SYM(UpdateTexture); SYM(SetRenderDrawColor);
    SYM(RenderClear); SYM(RenderTexture); SYM(RenderPresent); SYM(PollEvent); SYM(WaitEventTimeout);
    SYM(GetKeyboardState); SYM(GetWindowFlags); SYM(SetWindowFullscreen); SYM(OpenGamepad); SYM(CloseGamepad);
    SYM(GetGamepadID); SYM(GetGamepadButton); SYM(GetGamepadAxis); SYM(OpenAudioDeviceStream);
    SYM(ResumeAudioStreamDevice); SYM(PutAudioStreamData); SYM(GetAudioStreamQueued); SYM(ClearAudioStream);
    SYM(DestroyAudioStream);
    *(void **)&sdl.RumbleGamepad = dlsym(lib, "SDL_RumbleGamepad");
    *(void **)&sdl.AddGamepadMappingsFromFile = dlsym(lib, "SDL_AddGamepadMappingsFromFile");
    SYM(ShowOpenFileDialog); SYM(ShowSimpleMessageBox); SYM(Quit); SYM(GetError);
#undef SYM
#ifdef __APPLE__
    sdl_library = lib;
#endif
    return 1;
}

/* ---------------------------------------------------------------- the window (the main thread) */

static void *window, *renderer, *texture, *prev_texture, *overlay;
static void *pads[4]; /* the gamepads, one per console port in the order they were plugged in (pads.h) */
static uint64_t cur_at, prev_at, last_present; /* when the newest and the one before it were made, and the last picture shown */
static char settings_path[4096];
static pthread_mutex_t menu_lock = PTHREAD_MUTEX_INITIALIZER; /* the menu's state: the main thread changes it, RT64's render thread paints it */
/* The picture's layout and the screen's sync from the menu's rows (view.h): the aspect choice sets what the renderer treats as
   the whole screen, VSYNC makes a present wait for the display (SDL3 presents without it unless asked). */
static void apply_view(void) {
    int w, h, mode;
    if (!renderer) return;
    vw_logical(ps_value("aspect"), &w, &h, &mode);
    sdl.SetRenderLogicalPresentation(renderer, w, h, mode);
    sdl.SetRenderVSync(renderer, ps_value("vsync") ? 1 : 0);
}
/* A gamepad plugged in takes the first free port below the "players" choice; one unplugged frees its port. */
static void pad_added(uint32_t which) {
    int taken[4];
    for (int i = 0; i < 4; i++) taken[i] = pads[i] != NULL;
    int slot = pd_slot(taken, ps_value("players") + 1); /* the row's values are "1" to "4" */
    if (slot >= 0) pads[slot] = sdl.OpenGamepad(which);
}
static void pad_removed(uint32_t which);
/* extra SDL_GameControllerDB-style mapping lines for pads SDL doesn't know: PORT_GAMEPADDB, else gamecontrollerdb.txt next to the settings */
static void load_gamepad_db(void) {
    const char *named = getenv("PORT_GAMEPADDB");
    char path[4200];
    if (named && *named) snprintf(path, sizeof path, "%s", named);
    else {
        snprintf(path, sizeof path, "%s", settings_path);
        char *slash = strrchr(path, '/');
        snprintf(slash ? slash + 1 : path, sizeof path - (size_t)(slash ? slash + 1 - path : 0), "gamecontrollerdb.txt");
    }
    FILE *f = fopen(path, "r");
    if (!f) return;
    fclose(f);
    if (sdl.AddGamepadMappingsFromFile && sdl.AddGamepadMappingsFromFile(path) < 0) fprintf(stderr, "the gamepad mappings in %s weren't read: %s\n", path, sdl.GetError());
}
static void load_settings(void) {
    const char *options = getenv("PORT_OPTIONS"); /* the project's port options: what the rows start as (settings.h) */
    if (options && *options) ps_options(options);
    const char *kept = getenv("PORT_SETTINGS");
    snprintf(settings_path, sizeof settings_path, "%s", kept && *kept ? kept : "settings.ini");
    ps_load(settings_path);
    load_gamepad_db();
    const char *library = getenv("PORT_RECOMP_UI"); /* recomp-ui's menu model in place of settings.h's own (recomp_ui.h) */
    if (library && *library && !rui_start(library)) fprintf(stderr, "settings menu: the built-in one\n");
}
static void menu_toggle(void) {
    pthread_mutex_lock(&menu_lock);
    if (rui.menu) rui_toggle();
    else port_menu.open = !port_menu.open;
    pthread_mutex_unlock(&menu_lock);
}
static int texture_w, texture_h;
static uint64_t fps_since;
static unsigned fps_frames;
static pthread_mutex_t lock = PTHREAD_MUTEX_INITIALIZER;
static uint8_t *frame; /* the newest frame, RGB, from a game thread */
static int frame_w, frame_h, frame_new;
static uint16_t held_buttons[4];
static int8_t held_x[4], held_y[4];
static int held_plugged[4], held_pak[4]; /* a gamepad is on this port; and it can shake (the Rumble Pak the game finds) */

static const char *title(void) {
    const char *t = getenv("PORT_TITLE");
    return t && *t ? t : "Game";
}

/* ---------------------------------------------------------------- the port's splash screen (splash.h) */

static PortSplash splash;
static void *splash_texture;
static uint64_t splash_until;  /* a splash laid over the game's boot logos: shown until then (0: not now) */
static void quit(void);

static void splash_show(void) {
    float rect[4];
    vw_menu(ps_value("aspect"), &rect[0], &rect[1], &rect[2], &rect[3]); /* the card is 4:3, as the menu is */
    sdl.RenderClear(renderer);
    sdl.RenderTexture(renderer, splash_texture, NULL, rect);
}

/* The splash before the game starts: shown for its length, or until any key or button; the window answers its events
   meanwhile (closing it quits). The game has not been started, so nothing it does is hidden or heard. */
static void splash_wait(void) {
    uint64_t end = sdl.GetTicksNS() + splash.tenths * 100000000ULL;
    SdlEvent e;
    while (sdl.GetTicksNS() < end) {
        splash_show();
        sdl.RenderPresent(renderer);
        if (!sdl.WaitEventTimeout(&e, 16)) continue;
        do {
            uint32_t which;
            memcpy(&which, e.bytes + EV_PAD_WHICH, 4);
            if (e.type == SDL_EVENT_QUIT) quit();
            if (e.type == SDL_EVENT_KEY_DOWN || e.type == SDL_EVENT_GAMEPAD_BUTTON_DOWN) return;
            if (e.type == SDL_EVENT_GAMEPAD_ADDED) pad_added(which); /* announced once: the game would miss it */
        } while (sdl.PollEvent(&e));
    }
}

/* PORT_SPLASH names the file (the exports' launchers set it; nothing is shown without one, or with a file that isn't one). */
static void splash_begin(void) {
    const char *path = getenv("PORT_SPLASH");
    if (!path || !*path || !sp_load(path, &splash)) return;
    splash_texture = sdl.CreateTexture(renderer, SDL_PIXELFORMAT_RGBA32, SDL_TEXTUREACCESS_STREAMING, SP_W, SP_H);
    if (!splash_texture || !sdl.UpdateTexture(splash_texture, NULL, splash.rgba, SP_W * 4)) {
        fprintf(stderr, "the splash screen couldn't be drawn: %s\n", sdl.GetError());
        return;
    }
    free(splash.rgba);
    splash.rgba = NULL;
    if (splash.mode == SP_BEFORE) splash_wait();
    else splash_until = sdl.GetTicksNS() + splash.tenths * 100000000ULL;
}

int port_sdl_start(void) {
    if (!load_sdl()) {
        fprintf(stderr, "PORT_WINDOW: SDL3 isn't here (PORT_SDL names it)\n");
        return 0;
    }
    sdl.SetHint("SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS", "1");
    /* the game's window opens in front: this program isn't an app bundle, so without the hint its window opened
       behind the app that started it (a Play from the app showed a window nobody could see) */
    sdl.SetHint("SDL_FORCE_RAISEWINDOW", "1");
    if (!sdl.Init(SDL_INIT_VIDEO | SDL_INIT_AUDIO | SDL_INIT_GAMEPAD)) {
        fprintf(stderr, "SDL_Init: %s\n", sdl.GetError());
        return 0;
    }
#ifdef __APPLE__
    const char *adapter = getenv("PORT_RT64");
    if (adapter && *adapter) {
        window = sdl.CreateWindow(title(), 960, 720, SDL_WINDOW_RESIZABLE | SDL_WINDOW_HIGH_PIXEL_DENSITY | SDL_WINDOW_METAL);
        if (window && sdl.RaiseWindow) sdl.RaiseWindow(window);
        load_settings();
        if (window && open_rt64(sdl_library, window, adapter)) {
            if (ps_value("fullscreen")) sdl.SetWindowFullscreen(window, true);
            return 1;
        }
        sdl.Quit();
        return 0;
    }
#endif
    window = sdl.CreateWindow(title(), 960, 720, SDL_WINDOW_RESIZABLE | SDL_WINDOW_HIGH_PIXEL_DENSITY);
    if (window && sdl.RaiseWindow) sdl.RaiseWindow(window);
    renderer = window ? sdl.CreateRenderer(window, NULL) : NULL; /* SDL3 presents without vsync unless asked */
    if (!renderer) {
        fprintf(stderr, "SDL: no window: %s\n", sdl.GetError());
        sdl.Quit();
        return 0;
    }
    sdl.SetRenderDrawColor(renderer, 0, 0, 0, 255);
    sdl.RenderClear(renderer);
    sdl.RenderPresent(renderer);
    /* PORT_FULLSCREEN=1: the whole screen from the start (the Steam Deck's launcher, steamdeck.py), for a handheld
       with no key to make it so; F still leaves it */
    const char *full = getenv("PORT_FULLSCREEN");
    load_settings();
    apply_view(); /* the console's 4:3 unless the options or the menu say otherwise */
    if ((full && *full && *full != '0') || ps_value("fullscreen")) sdl.SetWindowFullscreen(window, true);
    splash_begin(); /* the port option "splash screen": before the game starts, or laid over its first moments */
    fps_since = sdl.GetTicksNS();
    fps_frames = 0;
    fprintf(stderr, "playing in a window of its own (SDL3)\n");
    return 1;
}

static void quit(void) {
    fprintf(stderr, "the window was closed\n");
#ifdef __APPLE__
    pthread_mutex_lock(&rt64_lock);
    if (rt64) rt64->close();
    rt64 = NULL;
    pthread_mutex_unlock(&rt64_lock);
    if (rt64_view) destroy_rt64_view(rt64_view);
#endif
    sdl.Quit();
    exit(0);
}

/* ---------------------------------------------------------------- the ROM, chosen in SDL3's own file dialog */

static int is_rom(const char *path) {
    FILE *f = path && *path ? fopen(path, "rb") : NULL;
    uint8_t b[4] = {0};
    if (!f) return 0;
    size_t n = fread(b, 1, 4, f);
    fclose(f);
    uint32_t magic = (uint32_t)b[0] << 24 | (uint32_t)b[1] << 16 | (uint32_t)b[2] << 8 | b[3];
    return n == 4 && (magic == 0x80371240 || magic == 0x37804012 || magic == 0x40123780); /* .z64, .v64, .n64 */
}

static struct { int done; char path[4096]; } chosen;

static void picked(void *userdata, const char *const *files, int filter) {
    (void)userdata; (void)filter;
    if (!files) fprintf(stderr, "the file dialog failed: %s\n", sdl.GetError());
    snprintf(chosen.path, sizeof chosen.path, "%s", files && files[0] ? files[0] : "");
    chosen.done = 1;
}

/* The player's ROM: the one they chose before (PORT_ROM_MEMORY, a file holding its path), else one they choose now,
   asked again until it is an N64 ROM; cancelling quits. */
const char *port_sdl_rom(void) {
    static char path[4096];
    const char *memory = getenv("PORT_ROM_MEMORY");
    FILE *f = memory ? fopen(memory, "r") : NULL;
    if (f) {
        size_t n = fread(path, 1, sizeof path - 1, f);
        path[n] = 0;
        fclose(f);
        if (is_rom(path)) return path;
    }
    static const SdlFileFilter filters[] = {{"N64 ROM", "z64;v64;n64;rom;bin"}, {"All files", "*"}};
    for (;;) {
        chosen.done = 0;
        sdl.ShowOpenFileDialog(picked, NULL, window, filters, 2, NULL, false);
        while (!chosen.done) { /* the dialog answers on this thread, while its events are read */
            SdlEvent e;
            if (sdl.WaitEventTimeout(&e, 100) && e.type == SDL_EVENT_QUIT) quit();
        }
        if (!chosen.path[0]) quit(); /* cancelled */
        if (is_rom(chosen.path)) break;
        char message[512];
        snprintf(message, sizeof message, "Choose your ROM of %s: a .z64, .v64 or .n64 file.", title());
        sdl.ShowSimpleMessageBox(SDL_MESSAGEBOX_ERROR, "That file isn't an N64 ROM", message, window);
    }
    snprintf(path, sizeof path, "%s", chosen.path);
    if (memory && (f = fopen(memory, "w"))) { fputs(path, f); fclose(f); }
    return path;
}

/* ---------------------------------------------------------------- the controls and the picture */

static void toggle_fullscreen(int leave) {
    int full = (sdl.GetWindowFlags(window) & SDL_WINDOW_FULLSCREEN) != 0;
    if (leave && !full) return;
    sdl.SetWindowFullscreen(window, !full);
}

static int axis(int16_t v) { return v > 32767 * 15 / 100 || v < -32767 * 15 / 100 ? v * 80 / 32767 : 0; }

static void read_controls(void) {
    const uint8_t *k = sdl.GetKeyboardState(NULL);
    uint16_t b = 0;
    int x = 0, y = 0;
    if (k[S_UP]) { b |= 0x0800; y += 80; }
    if (k[S_DOWN]) { b |= 0x0400; y -= 80; }
    if (k[S_LEFT]) { b |= 0x0200; x -= 80; }
    if (k[S_RIGHT]) { b |= 0x0100; x += 80; }
    if (k[S_X]) b |= 0x8000;
    if (k[S_Z] || k[S_C]) b |= 0x4000;
    if (k[S_RETURN]) b |= 0x1000;
    if (k[S_SPACE]) b |= 0x2000;
    if (k[S_Q]) b |= 0x0020;
    if (k[S_W]) b |= 0x0010;
    if (k[S_I]) b |= 0x0008;
    if (k[S_K]) b |= 0x0004;
    if (k[S_J]) b |= 0x0002;
    if (k[S_L]) b |= 0x0001;
    uint16_t pb[4] = {b, 0, 0, 0};
    int px[4] = {x, 0, 0, 0}, py[4] = {y, 0, 0, 0}, plugged[4] = {1, 0, 0, 0}, pak[4] = {0, 0, 0, 0};
    int choice[PT_TARGETS] = {ps_value("pad_a"), ps_value("pad_b"), ps_value("pad_z"), ps_value("pad_l"), ps_value("pad_r"),
                              ps_value("pad_start")};
    static const int source_button[PD_SOURCES] = {G_SOUTH, G_EAST, G_WEST, G_NORTH, G_LSHOULDER, G_RSHOULDER, -1, -1, G_START,
                                                  G_LSTICK, G_RSTICK};
    int rumble = ps_value("rumble");
    for (int i = 0; i < 4; i++) {
        void *g = pads[i];
        if (!g) continue;
        plugged[i] = 1;
        pak[i] = rumble && sdl.RumbleGamepad != NULL;
        uint16_t held = 0;
        for (int k = 0; k < PD_SOURCES; k++)
            if (source_button[k] >= 0 && sdl.GetGamepadButton(g, source_button[k])) held |= (uint16_t)(1u << k);
        if (sdl.GetGamepadAxis(g, A_LTRIGGER) > 8000) held |= 1u << PD_LTRIGGER;
        if (sdl.GetGamepadAxis(g, A_RTRIGGER) > 8000) held |= 1u << PD_RTRIGGER;
        pb[i] |= pd_map(held, choice);
        if (sdl.GetGamepadButton(g, G_UP)) pb[i] |= 0x0800;
        if (sdl.GetGamepadButton(g, G_DOWN)) pb[i] |= 0x0400;
        if (sdl.GetGamepadButton(g, G_LEFT)) pb[i] |= 0x0200;
        if (sdl.GetGamepadButton(g, G_RIGHT)) pb[i] |= 0x0100;
        int sx = axis(sdl.GetGamepadAxis(g, A_LX)), sy = -axis(sdl.GetGamepadAxis(g, A_LY));
        if (sx) px[i] = sx;
        if (sy) py[i] = sy;
        int cx = sdl.GetGamepadAxis(g, A_RX), cy = sdl.GetGamepadAxis(g, A_RY);
        if (cx > 16384) pb[i] |= 0x0001;
        if (cx < -16384) pb[i] |= 0x0002;
        if (cy > 16384) pb[i] |= 0x0004;
        if (cy < -16384) pb[i] |= 0x0008;
    }
    b = pb[0]; x = px[0]; y = py[0];
    if (port_menu.open) memset(pb, 0, sizeof pb), memset(px, 0, sizeof px), memset(py, 0, sizeof py); /* the menu has the keys: the game gets none */
    pthread_mutex_lock(&lock);
    for (int i = 0; i < 4; i++) {
        held_buttons[i] = pb[i];
        held_x[i] = (int8_t)(px[i] > 80 ? 80 : px[i] < -80 ? -80 : px[i]);
        held_y[i] = (int8_t)(py[i] > 80 ? 80 : py[i] < -80 ? -80 : py[i]);
        held_plugged[i] = plugged[i];
        held_pak[i] = pak[i];
    }
    pthread_mutex_unlock(&lock);
}

/* One key or button for the open menu: apply what it changed, keep the choices, and act on Quit. */
#ifdef __APPLE__
/* RT64's render thread asks, once per presented frame, for the menu's panel (rt64/adapter.cpp copies only that
   rectangle over the game): painted into the drawable-sized buffer, then made opaque over a dark backing, because a
   copy replaces what is there rather than blending with it. */
static int rt64_paint(uint8_t *rgba, uint32_t w, uint32_t h, PortRt64Rect *rect) {
    pthread_mutex_lock(&menu_lock);
    int open = port_menu.open;
    if (open) ps_draw(rgba, (int)w, (int)h);
    pthread_mutex_unlock(&menu_lock);
    if (!open || ps_panel.w <= 0) return 0;
    for (int y = ps_panel.y; y < ps_panel.y + ps_panel.h; y++)
        for (int x = ps_panel.x; x < ps_panel.x + ps_panel.w; x++) {
            uint8_t *p = rgba + ((size_t)y * w + x) * 4;
            for (int k = 0; k < 3; k++) p[k] = (uint8_t)((p[k] * p[3] + 16 * (255 - p[3])) / 255);
            p[3] = 255;
        }
    rect->x = (uint32_t)ps_panel.x; rect->y = (uint32_t)ps_panel.y;
    rect->width = (uint32_t)ps_panel.w; rect->height = (uint32_t)ps_panel.h;
    return 1;
}
#endif

static void scale_textures(void);
static void menu_input(int nav) {
    pthread_mutex_lock(&menu_lock);
    port_menu.changed = 0;
    int result = rui.menu ? rui_input(nav) : ps_input(nav);
    pthread_mutex_unlock(&menu_lock);
    if (port_menu.changed) {
        sdl.SetWindowFullscreen(window, ps_value("fullscreen") != 0);
        apply_view();
        scale_textures();
        if (!ps_save(settings_path)) fprintf(stderr, "the settings couldn't be kept in %s\n", settings_path);
    }
    if (result == PS_QUIT) quit();
}

/* The textures' scaling: sharp pixels, or smooth when the menu says so. */
static void scale_textures(void) {
    int mode = ps_value("smooth") ? SDL_SCALEMODE_LINEAR : SDL_SCALEMODE_NEAREST;
    if (texture) sdl.SetTextureScaleMode(texture, mode);
    if (prev_texture) sdl.SetTextureScaleMode(prev_texture, mode);
}

/* The picture at time `now`: the newest frame, or with "60 fps" (settings.h) the game's last two blended by how far
   `now` is from the newest (present.h), so a screen faster than the console's retrace shows motion between frames.
   Then the menu over it. */
static void draw_picture(uint64_t now, int blend) {
    if (splash_until) { /* the port's splash over the game's boot logos: the game runs underneath */
        if (now < splash_until) { splash_show(); return; }
        splash_until = 0;
    }
    sdl.RenderClear(renderer);
    if (texture) {
        int weight = blend && prev_texture && prev_at ? pr_weight(now, prev_at, cur_at) : 255;
        if (blend && weight < 255) {
            sdl.SetTextureBlendMode(prev_texture, 0);
            sdl.SetTextureAlphaMod(prev_texture, 255);
            sdl.RenderTexture(renderer, prev_texture, NULL, NULL);
            sdl.SetTextureBlendMode(texture, SDL_BLENDMODE_BLEND);
            sdl.SetTextureAlphaMod(texture, (uint8_t)weight);
        } else if (blend) {
            sdl.SetTextureBlendMode(texture, 0);
            sdl.SetTextureAlphaMod(texture, 255);
        }
        sdl.RenderTexture(renderer, texture, NULL, NULL);
    }
    if (port_menu.open) {
        static uint8_t panel[640 * 480 * 4];
        if (!overlay) {
            overlay = sdl.CreateTexture(renderer, SDL_PIXELFORMAT_RGBA32, SDL_TEXTUREACCESS_STREAMING, 640, 480);
            if (overlay) sdl.SetTextureBlendMode(overlay, SDL_BLENDMODE_BLEND);
        }
        ps_draw(panel, 640, 480);
        float rect[4];
        vw_menu(ps_value("aspect"), &rect[0], &rect[1], &rect[2], &rect[3]); /* SDL_FRect: x, y, w, h */
        if (overlay && sdl.UpdateTexture(overlay, NULL, panel, 640 * 4)) sdl.RenderTexture(renderer, overlay, NULL, rect);
    }
}

/* Between two retraces (host.c's wait for the next one, through live.c): with "60 fps" on, show the picture again
   whenever the screen is due one, blended further toward the newest frame. The game's own timing is the retrace's:
   this only draws. */
void port_sdl_tick(void) {
    if (!renderer || !prev_texture || !ps_value("fps60")) return;
    const char *hz = getenv("PORT_PRESENT_HZ");
    uint64_t now = sdl.GetTicksNS();
    if (!pr_due(now, last_present, pr_interval(hz ? atoi(hz) : 60))) return;
    draw_picture(now, 1);
    if (sdl.RenderPresent(renderer)) last_present = now;
}

static void pad_removed(uint32_t which) {
    for (int i = 0; i < 4; i++)
        if (pads[i] && sdl.GetGamepadID(pads[i]) == which) {
            sdl.CloseGamepad(pads[i]);
            pads[i] = NULL;
        }
}

void port_sdl_pump(void) {
    SdlEvent e;
    while (sdl.PollEvent(&e)) {
        uint32_t which;
        memcpy(&which, e.bytes + EV_PAD_WHICH, 4);
        if (splash_until && (e.type == SDL_EVENT_KEY_DOWN || e.type == SDL_EVENT_GAMEPAD_BUTTON_DOWN)) splash_until = 0; /* any key skips it */
        if (e.type == SDL_EVENT_QUIT) quit();
        else if (e.type == SDL_EVENT_KEY_DOWN && !e.bytes[EV_KEY_REPEAT]) {
            int32_t code;
            memcpy(&code, e.bytes + EV_KEY_SCANCODE, 4);
            if ((renderer || rt64_menu) && (code == S_TAB || code == S_F1)) menu_toggle();
            else if (port_menu.open) {
                int nav = code == S_UP ? PS_UP : code == S_DOWN ? PS_DOWN : code == S_LEFT ? PS_LEFT :
                          code == S_RIGHT ? PS_RIGHT : code == S_RETURN || code == S_SPACE ? PS_ACCEPT :
                          code == S_ESCAPE ? PS_BACK : -1;
                if (nav >= 0) menu_input(nav);
            } else {
                if (code == S_F || code == S_F11) toggle_fullscreen(0);
                if (code == S_ESCAPE) toggle_fullscreen(1);
            }
        } else if (e.type == SDL_EVENT_GAMEPAD_BUTTON_DOWN && (renderer || rt64_menu)) {
            int button = e.bytes[EV_PAD_BUTTON];
            if (button == G_BACK) menu_toggle();
            else if (port_menu.open) {
                int nav = button == G_UP ? PS_UP : button == G_DOWN ? PS_DOWN : button == G_LEFT ? PS_LEFT :
                          button == G_RIGHT ? PS_RIGHT : button == G_SOUTH ? PS_ACCEPT : button == G_EAST ? PS_BACK : -1;
                if (nav >= 0) menu_input(nav);
            }
        } else if (e.type == SDL_EVENT_GAMEPAD_ADDED) { /* SDL3 announces the ones already plugged in too */
            pthread_mutex_lock(&lock);
            pad_added(which);
            pthread_mutex_unlock(&lock);
        } else if (e.type == SDL_EVENT_GAMEPAD_REMOVED) {
            pthread_mutex_lock(&lock);
            pad_removed(which);
            pthread_mutex_unlock(&lock);
        }
    }
    read_controls();
    if (!renderer) return;  /* RT64 presents through its own Metal layer. */
    int fresh = 0, blend = ps_value("fps60");
    pthread_mutex_lock(&lock);
    if (frame_new) {
        int same = texture && texture_w == frame_w && texture_h == frame_h;
        if (!same) { /* a new size: nothing of the old pictures is worth blending */
            if (texture) sdl.DestroyTexture(texture);
            if (prev_texture) sdl.DestroyTexture(prev_texture);
            texture = prev_texture = NULL;
            prev_at = 0;
        } else if (blend) { /* the picture shown becomes the one to blend from: its texture is kept, the older one reused */
            void *older = prev_texture;
            prev_texture = texture; texture = older;
            prev_at = cur_at;
        } else prev_at = 0;
        if (!blend && prev_texture) { sdl.DestroyTexture(prev_texture); prev_texture = NULL; }
        if (!texture) {
            texture = sdl.CreateTexture(renderer, SDL_PIXELFORMAT_RGB24, SDL_TEXTUREACCESS_STREAMING, frame_w, frame_h);
            scale_textures(); /* sharp, as the browser's, unless the menu says smooth */
            texture_w = frame_w; texture_h = frame_h;
        }
        if (texture) fresh = sdl.UpdateTexture(texture, NULL, frame, frame_w * 3);
        cur_at = sdl.GetTicksNS();
        frame_new = 0;
    }
    pthread_mutex_unlock(&lock);
    draw_picture(sdl.GetTicksNS(), blend);
    bool presented = sdl.RenderPresent(renderer);
    if (presented) last_present = sdl.GetTicksNS();
    /* Count new pictures, not the retraces that redraw the previous picture. Window calls stay on this thread. */
    if (fresh && presented) fps_frames++;
    uint64_t now = sdl.GetTicksNS(), elapsed = now - fps_since;
    if (elapsed >= 1000000000ULL) {
        char caption[1024];
        if (ps_value("fps")) snprintf(caption, sizeof caption, "%s — %.1f FPS", title(), fps_frames * 1e9 / elapsed);
        else snprintf(caption, sizeof caption, "%s", title());
        sdl.SetWindowTitle(window, caption);
        fps_since = now;
        fps_frames = 0;
    }
}

/* ---------------------------------------------------------------- what the game's threads leave */

void port_sdl_frame(const uint8_t *rgb, int w, int h) {
    if (!renderer || w <= 0 || h <= 0) return;
    pthread_mutex_lock(&lock);
    if (!frame || frame_w * frame_h != w * h) { free(frame); frame = malloc((size_t)w * h * 3); }
    frame_w = w; frame_h = h;
    if (frame) { memcpy(frame, rgb, (size_t)w * h * 3); frame_new = 1; }
    pthread_mutex_unlock(&lock);
}

int port_sdl_input(uint16_t *buttons, int8_t *x, int8_t *y) {
    pthread_mutex_lock(&lock);
    *buttons = held_buttons[0]; *x = held_x[0]; *y = held_y[0];
    pthread_mutex_unlock(&lock);
    return 1;
}

/* Controller `i` (1 to 3; 0 is port_sdl_input's): 1 if a gamepad is plugged into that port. */
int port_sdl_pad(int i, uint16_t *buttons, int8_t *x, int8_t *y) {
    if (i < 0 || i > 3) return 0;
    pthread_mutex_lock(&lock);
    int plugged = held_plugged[i];
    *buttons = held_buttons[i]; *x = held_x[i]; *y = held_y[i];
    pthread_mutex_unlock(&lock);
    return plugged;
}

/* Whether the game finds a Rumble Pak in this port (the "Rumble Pak" choice, and a gamepad that can shake), and what its
   motor does: on shakes the gamepad until told off (SDL stops it by itself after its duration, so a game that dies
   leaves it quiet). */
int port_sdl_rumble_ok(int ch) {
    if (ch < 0 || ch > 3) return 0;
    pthread_mutex_lock(&lock);
    int ok = held_pak[ch];
    pthread_mutex_unlock(&lock);
    return ok;
}
void port_sdl_rumble(int ch, int on) {
    if (ch < 0 || ch > 3) return;
    pthread_mutex_lock(&lock);
    if (pads[ch] && sdl.RumbleGamepad) sdl.RumbleGamepad(pads[ch], on ? 0xA000 : 0, on ? 0xA000 : 0, on ? 60000 : 0);
    pthread_mutex_unlock(&lock);
}

/* The sound, pushed into an SDL3 audio stream as the game makes it (SDL3 converts to the device's rate). More than a
   quarter of a second waiting means the game ran ahead of the speakers: what waits is dropped, so the sound never
   lags the picture. */
void port_sdl_audio(const int16_t *lr, int frames, int hz) {
    static void *stream;
    static int failed, stream_hz;
    if (failed || frames <= 0) return;
    if (!stream || stream_hz != hz) { /* (a new rate: a new stream) */
        if (stream) sdl.DestroyAudioStream(stream);
        SdlAudioSpec spec = {SDL_AUDIO_S16LE, 2, hz};
        stream = sdl.OpenAudioDeviceStream(SDL_AUDIO_DEVICE_DEFAULT_PLAYBACK, &spec, NULL, NULL);
        if (!stream) {
            fprintf(stderr, "SDL_OpenAudioDeviceStream: %s: playing without sound\n", sdl.GetError());
            failed = 1;
            return;
        }
        stream_hz = hz;
        sdl.ResumeAudioStreamDevice(stream);
    }
    if (sdl.GetAudioStreamQueued(stream) > hz) sdl.ClearAudioStream(stream); /* hz bytes: 1/4 s of 16-bit stereo */
    int volume = ps_value("volume"); /* the choice's index: 0 to 10, tenths */
    if (volume >= 10) { sdl.PutAudioStreamData(stream, lr, frames * 4); return; }
    int16_t scaled[2048];
    for (int done = 0; done < frames * 2;) {
        int n = frames * 2 - done < 2048 ? frames * 2 - done : 2048;
        for (int i = 0; i < n; i++) scaled[i] = (int16_t)(lr[done + i] * volume / 10);
        sdl.PutAudioStreamData(stream, scaled, n * 2);
        done += n;
    }
}
#endif
