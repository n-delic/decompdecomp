/* decompdecomp's headless video plugin for the reversing emulator (consoles/n64/emulator): draws nothing, but
   finishes each display list as the RDP would, raising the DP interrupt, so a game that waits for its frame goes on
   (the core's own dummy never raises it: a game stops after its first graphics task).

   It counts the game's frames, the graphics tasks it hands the RSP (DecompFrames, which the input plugin reads to
   time its script by frames: EMU_INPUT_CLOCK=frames), and writes RDRAM as a task is handed over
   (EMU_FRAME_DUMP=n:path,...: at the game's nth frame, its display list finished, big-endian as the console holds
   it), so a frame of the console's compares with the WebAssembly port's same frame (its PORT_FRAME_DUMPS) whatever
   either took to get there. EMU_VI_FRAME_DUMP=vi:path,... captures the first submitted task at or after each
   requested retrace, including when a game draws no frame at that exact retrace. */
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "m64p_plugin.h"
#include "m64p_types.h"
#include "live.h"

static GFX_INFO gfx;
static int ready;
static unsigned int frames;
static unsigned vis; /* video refreshes so far: one a retrace */
static unsigned last_task_vi;
static int had_task;
EXPORT unsigned int CALL DecompFrames(void) { return frames; }

static void frame_dumps(const char *requests, int by_vi) {
    for (const char *p = requests; p && *p;) {
        char *end;
        unsigned long at = strtoul(p, &end, 10);
        if (*end != ':') return;
        const char *path = end + 1;
        size_t n = strcspn(path, ",");
        if ((by_vi ? ((!had_task || at > last_task_vi) && at <= vis) : at == frames) && n < 4096) {
            char name[4096];
            memcpy(name, path, n); name[n] = 0;
            FILE *f = fopen(name, "wb");
            size_t words = (getenv("EMU_8MB") ? 8u << 20 : 4u << 20) / 4;
            if (f) {
                const uint32_t *rdram = (const uint32_t *)gfx.RDRAM; /* host-order words */
                for (size_t i = 0; i < words; i++) {
                    uint32_t w = rdram[i];
                    unsigned char b[4] = {w >> 24, w >> 16, w >> 8, w};
                    fwrite(b, 1, 4, f);
                }
                fclose(f);
                /* the task the RSP was given (the OSTask libultra leaves in DMEM at 0xFC0, 64 bytes, pointers
                   physical), beside the dump as NAME.task: a game keeps its own copy of the task wherever it likes, so
                   scanning RAM for it (tools/n64_frame_compare.py) can miss it or find something else */
                if (strlen(name) + 6 < sizeof name) {
                    strcat(name, ".task");
                    FILE *t = fopen(name, "wb");
                    if (t) {
                        const uint32_t *dmem = (const uint32_t *)(gfx.DMEM + 0xFC0);
                        for (int i = 0; i < 16; i++) {
                            uint32_t w = dmem[i];
                            unsigned char b[4] = {w >> 24, w >> 16, w >> 8, w};
                            fwrite(b, 1, 4, t);
                        }
                        fclose(t);
                    }
                    name[strlen(name) - 5] = 0;
                }
                fprintf(stderr, "%s %lu %s\n", by_vi ? "viframedump" : "framedump", by_vi ? at : (unsigned long)frames, name);
            } else fprintf(stderr, "error can't write RDRAM to %s\n", name);
        }
        p = path + n + (path[n] == ',');
    }
}

static volatile uint32_t *live;
/* EMU_LIVE=file: the game's RAM as each graphics task is handed over, and the task, in the file the viewer reads
   (live.h): written under a seqlock, so the viewer takes a whole frame or tries again. */
static void live_frame(void) {
    if (!live) return;
    size_t words = (getenv("EMU_8MB") ? 8u << 20 : 4u << 20) / 4;
    const uint32_t *rdram = (const uint32_t *)gfx.RDRAM;
    const uint32_t *dmem = (const uint32_t *)(gfx.DMEM + 0xFC0);
    uint32_t seq = live[LIVE_SEQ / 4];
    __atomic_store_n(&live[LIVE_SEQ / 4], seq | 1, __ATOMIC_RELEASE);
    live[LIVE_FRAMES / 4] = frames;
    live[LIVE_VI / 4] = vis;
    volatile uint32_t *task = live + LIVE_TASK / 4, *out = live + LIVE_HEADER / 4;
    for (int i = 0; i < 16; i++) task[i] = __builtin_bswap32(dmem[i]);
    for (size_t i = 0; i < words; i++) out[i] = __builtin_bswap32(rdram[i]);
    __atomic_store_n(&live[LIVE_SEQ / 4], (seq | 1) + 1, __ATOMIC_RELEASE);
}

EXPORT m64p_error CALL PluginStartup(m64p_dynlib_handle core, void *context, void (*debug)(void *, int, const char *)) {
    (void)core; (void)context; (void)debug;
    live = live_map();
    return M64ERR_SUCCESS;
}
EXPORT m64p_error CALL PluginShutdown(void) { return M64ERR_SUCCESS; }
EXPORT m64p_error CALL PluginGetVersion(m64p_plugin_type *type, int *version, int *api, const char **name, int *caps) {
    if (type) *type = M64PLUGIN_GFX;
    if (version) *version = 0x010000;
    if (api) *api = 0x020200;
    if (name) *name = "decompdecomp headless video";
    if (caps) *caps = 0;
    return M64ERR_SUCCESS;
}
EXPORT int CALL InitiateGFX(GFX_INFO info) { gfx = info; ready = 1; return 1; }
/* EMU_TASK_LOG=file: "TASK VI" for each graphics task handed over: the retrace the console was at when the game started that
   task, so the port's virtual time (PORT_VTIME_TRACE) can reach each task at the retrace the console did: the console
   spends two to three retraces on a frame it adapts its frame rate to, which no per-task cost reproduces. */
static void task_log(void) {
    static FILE *log; static int tried;
    if (!tried) { const char *path = getenv("EMU_TASK_LOG"); tried = 1; if (path) log = fopen(path, "w"); }
    if (log) { fprintf(log, "%u %u\n", frames, vis); fflush(log); }
}
EXPORT void CALL ProcessDList(void) {
    if (!ready) return;
    frames++;
    task_log();
    frame_dumps(getenv("EMU_FRAME_DUMP"), 0);
    frame_dumps(getenv("EMU_VI_FRAME_DUMP"), 1);
    last_task_vi = vis;
    had_task = 1;
    live_frame();
    *gfx.MI_INTR_REG |= 0x20; /* MI_INTR_DP: the frame is drawn */
    gfx.CheckInterrupts();
}
EXPORT void CALL ProcessRDPList(void) {
    if (!ready) return;
    *gfx.DPC_CURRENT_REG = *gfx.DPC_END_REG; /* the command list consumed */
    *gfx.MI_INTR_REG |= 0x20;
    gfx.CheckInterrupts();
}
EXPORT void CALL ChangeWindow(void) {}
EXPORT void CALL MoveScreen(int x, int y) { (void)x; (void)y; }
EXPORT void CALL RomClosed(void) {}
EXPORT int CALL RomOpen(void) { return 1; }
EXPORT void CALL ShowCFB(void) {}
/* EMU_VI_LOG=file: a line each time the VI's status, origin or horizontal video changes, "task N status S origin O
   width W hvideo H": N the graphics tasks handed over so far. libultra's osViBlack blanks the picture by writing 0 to
   the horizontal video register (an active area no wide), leaving the status alone, so the file says when the console
   showed nothing, to compare with the port's PORT_SWAP_LOG (tools/n64_vi_compare.py). */
static void vi_log(void) {
    static FILE *log; static int tried; static unsigned last_status = ~0u, last_origin = ~0u, last_hvideo = ~0u;
    if (!ready || !gfx.VI_STATUS_REG || !gfx.VI_ORIGIN_REG) return;
    if (!tried) { const char *path = getenv("EMU_VI_LOG"); tried = 1; if (path) log = fopen(path, "w"); }
    if (!log) return;
    unsigned status = *gfx.VI_STATUS_REG, origin = *gfx.VI_ORIGIN_REG & 0xFFFFFF;
    unsigned hvideo = gfx.VI_H_START_REG ? *gfx.VI_H_START_REG : 0;
    if (status == last_status && origin == last_origin && hvideo == last_hvideo) return;
    last_status = status; last_origin = origin; last_hvideo = hvideo;
    fprintf(log, "task %u status %08X origin %06X width %u hvideo %08X vi %u\n", frames, status, origin,
            gfx.VI_WIDTH_REG ? *gfx.VI_WIDTH_REG : 0, hvideo, vis);
    fflush(log);
}
EXPORT void CALL UpdateScreen(void) { vis++; vi_log(); }
EXPORT void CALL ViStatusChanged(void) { vi_log(); }
EXPORT void CALL ViWidthChanged(void) {}
EXPORT void CALL ReadScreen2(void *dest, int *width, int *height, int front) { (void)dest; (void)front; if (width) *width = 0; if (height) *height = 0; }
EXPORT void CALL SetRenderingCallback(void (*callback)(int)) { (void)callback; }
EXPORT void CALL FBRead(unsigned int addr) { (void)addr; }
EXPORT void CALL FBWrite(unsigned int addr, unsigned int size) { (void)addr; (void)size; }
EXPORT void CALL FBGetFrameBufferInfo(void *info) { (void)info; }
EXPORT void CALL ResizeVideoOutput(int width, int height) { (void)width; (void)height; }
