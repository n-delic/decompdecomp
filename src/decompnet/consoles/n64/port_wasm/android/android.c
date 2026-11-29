/*
 * The game's side of the Android build (port/wasm/android.py), in place of live.c: the same calls (port_live_*), sent
 * to the app's activity (android/glue.c) over two sockets instead of drawn here.
 *
 * Why two processes: the game is a static 64-bit ARM Linux program (musl, built by the pinned Zig like the Retroid's
 * ROCKNIX port), so it needs no Android NDK; the activity is a small library that Android loads, which starts the game
 * (packed as lib/arm64-v8a/libgame.so, so Android installs it where programs may run) and shows what it sends.
 *
 * PORT_ANDROID_OUT: the socket this writes frames and sound to, each message a 1-byte kind and two 32-bit numbers:
 *   'F' width height, then width*height*3 bytes of RGB;  'A' frames hz, then frames*4 bytes of 16-bit stereo.
 * PORT_ANDROID_IN: the socket the activity writes the buttons to, 4 bytes at a time: N64 buttons (16 bits), stick x,
 * stick y. The newest wins. The socket closing (the app gone) ends the game.
 */
#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

static int out_fd = -1, in_fd = -1, active;
static pthread_mutex_t lock = PTHREAD_MUTEX_INITIALIZER;
static uint16_t held_buttons;
static int8_t held_x, held_y;

static int send_all(const void *data, size_t n) {
    const uint8_t *p = data;
    while (n) {
        ssize_t w = write(out_fd, p, n);
        if (w < 0 && errno == EINTR) continue;
        if (w <= 0) return 0;
        p += w; n -= (size_t)w;
    }
    return 1;
}

static void send_message(char kind, uint32_t a, uint32_t b, const void *data, size_t n) {
    uint8_t head[9] = {(uint8_t)kind};
    memcpy(head + 1, &a, 4);
    memcpy(head + 5, &b, 4);
    pthread_mutex_lock(&lock);
    int ok = send_all(head, sizeof head) && send_all(data, n);
    pthread_mutex_unlock(&lock);
    if (!ok) { fprintf(stderr, "the app closed: quitting\n"); _exit(0); }
}

void port_live_start(void) {
    const char *o = getenv("PORT_ANDROID_OUT"), *i = getenv("PORT_ANDROID_IN");
    if (!o || !i) { fprintf(stderr, "not started by the Android app: running without a screen\n"); return; }
    out_fd = atoi(o);
    in_fd = atoi(i);
    fcntl(in_fd, F_SETFL, fcntl(in_fd, F_GETFL) | O_NONBLOCK);
    active = 1;
}

int port_live_active(void) { return active; }
void port_live_gate(unsigned long next, const uint8_t *ram) { (void)next; (void)ram; }
void port_live_pump(void) {}
void port_live_app(const char *argv0) { (void)argv0; } /* the activity names the ROM */
const char *port_live_rom(void) { return NULL; }

void port_live_frame(const uint8_t *rgb, int w, int h) {
    if (active && w > 0 && h > 0) send_message('F', (uint32_t)w, (uint32_t)h, rgb, (size_t)w * h * 3);
}

void port_live_audio(const int16_t *lr, int frames, int hz) {
    if (active && frames > 0) send_message('A', (uint32_t)frames, (uint32_t)hz, lr, (size_t)frames * 4);
}

int port_live_input(uint16_t *buttons, int8_t *x, int8_t *y) {
    if (!active) return 0;
    uint8_t state[4];
    for (;;) {
        ssize_t r = read(in_fd, state, sizeof state);
        if (r == sizeof state) {
            held_buttons = (uint16_t)(state[0] | state[1] << 8);
            held_x = (int8_t)state[2];
            held_y = (int8_t)state[3];
            continue;
        }
        if (r == 0) { fprintf(stderr, "the app closed: quitting\n"); _exit(0); }
        break; /* EAGAIN: nothing new (a SOCK_SEQPACKET socket: each read is one whole message) */
    }
    *buttons = held_buttons;
    *x = held_x;
    *y = held_y;
    return 1;
}
