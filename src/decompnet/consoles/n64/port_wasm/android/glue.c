/*
 * The Android app's activity (port/wasm/android.py): a NativeActivity library, the only code Android runs itself. It
 * starts the game (android.c's program, packed as lib/arm64-v8a/libgame.so beside this) as a child process with the
 * user's ROM (lib/arm64-v8a/librom.so), shows the frames it sends, plays its sound through AAudio, and sends it the
 * buttons of the device's gamepad (the Retroid Pocket's own, or any controller Android sees).
 *
 * It is built with the pinned Zig and no Android NDK: freestanding, with the few Android and C library calls it makes
 * declared below and linked against stub libraries that only carry their names (android.py writes them), so the
 * device's own libandroid, libaaudio, liblog, libdl and libc answer at run time. Only calls whose arguments are plain
 * numbers and pointers are used, so no bionic structure layout matters (no pthread mutexes, no errno, no stdio).
 *
 * Buttons as the N64's: A is A, B, X and Y are B, the left stick and the d-pad steer, the right stick is the C
 * buttons, L1 is L, R1 is R, L2 and R2 are Z, START is START, SELECT is C-down. BACK quits.
 *
 * Touch controls (port/wasm/touch.py, the Porting tab's editor): lib/arm64-v8a/libtouch.so holds the layout, each
 * control drawn over the game at its own opacity untouched and pressed. Buttons press while any finger is on them (a
 * finger can slide from one to the next); a stick or d-pad keeps the finger that first touched it.
 */
typedef unsigned long size_t;
typedef long ssize_t;
typedef int int32_t;
typedef unsigned int uint32_t;
typedef unsigned short uint16_t;
typedef unsigned char uint8_t;
typedef signed char int8_t;
typedef long int64_t;
typedef int pid_t;
typedef unsigned long pthread_t;
#define NULL ((void *)0)

/* ---------------------------------------------------------------- what the device's libraries answer */

int socketpair(int, int, int, int *);
pid_t fork(void);
int execve(const char *, char *const *, char *const *);
ssize_t read(int, void *, size_t);
ssize_t send(int, const void *, size_t, int);
int open(const char *, int, ...);
int close(int);
int dup2(int, int);
int kill(pid_t, int);
pid_t waitpid(pid_t, int *, int);
int chmod(const char *, unsigned);
int usleep(unsigned);
void _exit(int);
void *malloc(size_t);
void *realloc(void *, size_t);
void free(void *);
void *memcpy(void *, const void *, size_t);
void *memset(void *, int, size_t);
size_t strlen(const char *);
int snprintf(char *, size_t, const char *, ...);
int pthread_create(pthread_t *, const void *, void *(*)(void *), void *);
int pthread_join(pthread_t, void **);
int __android_log_print(int, const char *, const char *, ...);
typedef struct { const char *dli_fname; void *dli_fbase; const char *dli_sname; void *dli_saddr; } Dl_info;
int dladdr(const void *, Dl_info *);

typedef struct ANativeWindow ANativeWindow;
typedef struct AInputQueue AInputQueue;
typedef struct AInputEvent AInputEvent;
typedef struct ALooper ALooper;
typedef struct { int32_t width, height, stride, format; void *bits; uint32_t reserved[6]; } ANativeWindow_Buffer;
int32_t ANativeWindow_getWidth(ANativeWindow *);
int32_t ANativeWindow_getHeight(ANativeWindow *);
int32_t ANativeWindow_setBuffersGeometry(ANativeWindow *, int32_t, int32_t, int32_t);
int32_t ANativeWindow_lock(ANativeWindow *, ANativeWindow_Buffer *, void *);
int32_t ANativeWindow_unlockAndPost(ANativeWindow *);
ALooper *ALooper_prepare(int);
int ALooper_pollOnce(int, int *, int *, void **);
void ALooper_wake(ALooper *);
void AInputQueue_attachLooper(AInputQueue *, ALooper *, int, void *, void *);
void AInputQueue_detachLooper(AInputQueue *);
int32_t AInputQueue_getEvent(AInputQueue *, AInputEvent **);
int32_t AInputQueue_preDispatchEvent(AInputQueue *, AInputEvent *);
void AInputQueue_finishEvent(AInputQueue *, AInputEvent *, int);
int32_t AInputEvent_getType(const AInputEvent *);
int32_t AKeyEvent_getAction(const AInputEvent *);
int32_t AKeyEvent_getKeyCode(const AInputEvent *);
float AMotionEvent_getAxisValue(const AInputEvent *, int32_t, size_t);
int32_t AInputEvent_getSource(const AInputEvent *);
int32_t AMotionEvent_getAction(const AInputEvent *);
size_t AMotionEvent_getPointerCount(const AInputEvent *);
int32_t AMotionEvent_getPointerId(const AInputEvent *, size_t);
float AMotionEvent_getX(const AInputEvent *, size_t);
float AMotionEvent_getY(const AInputEvent *, size_t);

typedef struct AAudioStreamBuilder AAudioStreamBuilder;
typedef struct AAudioStream AAudioStream;
typedef int (*AAudioCallback)(AAudioStream *, void *, void *, int32_t);
int AAudio_createStreamBuilder(AAudioStreamBuilder **);
void AAudioStreamBuilder_setSampleRate(AAudioStreamBuilder *, int32_t);
void AAudioStreamBuilder_setChannelCount(AAudioStreamBuilder *, int32_t);
void AAudioStreamBuilder_setFormat(AAudioStreamBuilder *, int32_t);
void AAudioStreamBuilder_setPerformanceMode(AAudioStreamBuilder *, int32_t);
void AAudioStreamBuilder_setDataCallback(AAudioStreamBuilder *, AAudioCallback, void *);
int AAudioStreamBuilder_openStream(AAudioStreamBuilder *, AAudioStream **);
int AAudioStreamBuilder_delete(AAudioStreamBuilder *);
int AAudioStream_requestStart(AAudioStream *);
int AAudioStream_requestPause(AAudioStream *);
int AAudioStream_close(AAudioStream *);

typedef struct ANativeActivity ANativeActivity;
typedef struct {
    void (*onStart)(ANativeActivity *);
    void (*onResume)(ANativeActivity *);
    void *(*onSaveInstanceState)(ANativeActivity *, size_t *);
    void (*onPause)(ANativeActivity *);
    void (*onStop)(ANativeActivity *);
    void (*onDestroy)(ANativeActivity *);
    void (*onWindowFocusChanged)(ANativeActivity *, int);
    void (*onNativeWindowCreated)(ANativeActivity *, ANativeWindow *);
    void (*onNativeWindowResized)(ANativeActivity *, ANativeWindow *);
    void (*onNativeWindowRedrawNeeded)(ANativeActivity *, ANativeWindow *);
    void (*onNativeWindowDestroyed)(ANativeActivity *, ANativeWindow *);
    void (*onInputQueueCreated)(ANativeActivity *, AInputQueue *);
    void (*onInputQueueDestroyed)(ANativeActivity *, AInputQueue *);
    void (*onContentRectChanged)(ANativeActivity *, const void *);
    void (*onConfigurationChanged)(ANativeActivity *);
    void (*onLowMemory)(ANativeActivity *);
} ANativeActivityCallbacks;
struct ANativeActivity {
    ANativeActivityCallbacks *callbacks;
    void *vm, *env, *clazz;
    const char *internalDataPath, *externalDataPath;
    int32_t sdkVersion;
    void *instance, *assetManager;
    const char *obbPath;
};
void ANativeActivity_finish(ANativeActivity *);
void ANativeActivity_setWindowFlags(ANativeActivity *, uint32_t, uint32_t);

enum { AF_UNIX = 1, SOCK_STREAM = 1, SOCK_SEQPACKET = 5, MSG_NOSIGNAL = 0x4000, O_WRONLY = 1, O_CREAT = 0100,
       O_TRUNC = 01000, SIGKILL = 9, SIGTERM = 15, SIGCONT = 18, SIGSTOP = 19, WINDOW_FORMAT_RGBX_8888 = 2,
       AINPUT_EVENT_TYPE_KEY = 1, AINPUT_EVENT_TYPE_MOTION = 2, AKEY_EVENT_ACTION_DOWN = 0, AKEY_EVENT_ACTION_UP = 1,
       AAUDIO_FORMAT_PCM_I16 = 1, AAUDIO_PERFORMANCE_MODE_LOW_LATENCY = 12, AWINDOW_FLAG_KEEP_SCREEN_ON = 0x80,
       AWINDOW_FLAG_FULLSCREEN = 0x400 };
#define LOG(...) __android_log_print(4, "decompdecomp", __VA_ARGS__)
#define LOAD(p) __atomic_load_n(p, __ATOMIC_ACQUIRE)
#define STORE(p, v) __atomic_store_n(p, v, __ATOMIC_RELEASE)

/* ---------------------------------------------------------------- the game */

static ANativeActivity *activity;
static pid_t game = -1;
static int frames_fd = -1, buttons_fd = -1;
static pthread_t reader;

static void load_touch(const char *path);

static void start_game(void) {
    Dl_info self;
    if (!dladdr((const void *)start_game, &self) || !self.dli_fname) { LOG("can't find the app's own folder"); return; }
    static char dir[1024], program[1100], rom[1100], save[1100], log[1100], out_env[64], in_env[64], save_env[1200];
    size_t n = strlen(self.dli_fname);
    while (n && self.dli_fname[n - 1] != '/') n--;
    if (n >= sizeof dir) return;
    memcpy(dir, self.dli_fname, n);
    dir[n] = 0;
    snprintf(program, sizeof program, "%slibgame.so", dir);
    snprintf(rom, sizeof rom, "%slibrom.so", dir);
    static char layout[1100];
    snprintf(layout, sizeof layout, "%slibtouch.so", dir);
    load_touch(layout);
    snprintf(save, sizeof save, "%s/game.eep", activity->internalDataPath);
    snprintf(log, sizeof log, "%s/play.log", activity->internalDataPath);
    int frames[2], buttons[2];
    if (socketpair(AF_UNIX, SOCK_STREAM, 0, frames) || socketpair(AF_UNIX, SOCK_SEQPACKET, 0, buttons)) {
        LOG("socketpair failed");
        return;
    }
    snprintf(out_env, sizeof out_env, "PORT_ANDROID_OUT=%d", frames[1]);
    snprintf(in_env, sizeof in_env, "PORT_ANDROID_IN=%d", buttons[1]);
    snprintf(save_env, sizeof save_env, "PORT_SAVE=%s", save);
    char *argv[] = {program, rom, "0", NULL};
    char *envp[] = {out_env, in_env, save_env, "PORT_TITLE=game", NULL};
    int log_fd = open(log, O_WRONLY | O_CREAT | O_TRUNC, 0644);
    pid_t pid = fork();
    if (pid == 0) { /* the child: only calls safe after fork in a program with threads */
        if (log_fd >= 0) { dup2(log_fd, 1); dup2(log_fd, 2); }
        close(frames[0]);
        close(buttons[0]);
        execve(program, argv, envp);
        _exit(127);
    }
    if (log_fd >= 0) close(log_fd);
    close(frames[1]);
    close(buttons[1]);
    if (pid < 0) { LOG("fork failed"); close(frames[0]); close(buttons[0]); return; }
    game = pid;
    frames_fd = frames[0];
    buttons_fd = buttons[0];
    LOG("started %s %s (pid %d), log in %s", program, rom, pid, log);
}

/* ---------------------------------------------------------------- the screen */

static ANativeWindow *window;
static int drawing; /* the reader is using `window`: onNativeWindowDestroyed waits for it */
static int geometry_w, geometry_h;

/* ---------------------------------------------------------------- touch controls */

typedef struct {
    uint8_t kind, output, alpha, alpha_pressed; /* kind: 0 button, 1 stick, 2 d-pad; output: 0 d-pad, 1 stick */
    float x, y, w, h;                            /* centre in screen fractions, size in screen heights */
    uint16_t mask, img_w, img_h;
    const uint8_t *rgba;
    int pressed, pointer;                        /* pointer: the finger a stick or d-pad keeps, or -1 */
    float dx, dy;                                /* a stick's or d-pad's push, -1..1 (down is +) */
} Control;
static Control *controls;
static int control_count, touch_enabled, touch_hide_with_pad, pad_used;
static float screen_w, screen_h; /* the window in touch coordinates (onContentRectChanged) */
static uint16_t touch_mask;
static float touch_x, touch_y;
static int touch_stick;

static void load_touch(const char *path) {
    int fd = open(path, 0);
    if (fd < 0) return;
    size_t size = 0, room = 1 << 20;
    uint8_t *data = malloc(room);
    for (ssize_t r; data && (r = read(fd, data + size, room - size)) > 0;) {
        size += (size_t)r;
        if (size == room) data = realloc(data, room *= 2);
    }
    close(fd);
    if (!data || size < 12 || data[0] != 'D' || data[1] != 'D' || data[2] != 'T' || data[3] != '1') return;
    uint32_t flags, count;
    memcpy(&flags, data + 4, 4);
    memcpy(&count, data + 8, 4);
    if (count > 64) return;
    controls = malloc(sizeof *controls * (count ? count : 1));
    size_t at = 12;
    for (uint32_t i = 0; i < count; i++) {
        Control *c = &controls[i];
        if (at + 28 > size) return;
        c->kind = data[at]; c->output = data[at + 1]; c->alpha = data[at + 2]; c->alpha_pressed = data[at + 3];
        memcpy(&c->x, data + at + 4, 4); memcpy(&c->y, data + at + 8, 4);
        memcpy(&c->w, data + at + 12, 4); memcpy(&c->h, data + at + 16, 4);
        memcpy(&c->mask, data + at + 20, 2); memcpy(&c->img_w, data + at + 22, 2); memcpy(&c->img_h, data + at + 24, 2);
        at += 28;
        size_t bytes = (size_t)c->img_w * c->img_h * 4;
        if (at + bytes > size) return;
        c->rgba = data + at;
        at += bytes;
        c->pointer = -1;
        control_count = (int)i + 1;
    }
    touch_enabled = flags & 1;
    touch_hide_with_pad = (flags & 2) != 0;
    LOG("%d touch controls", control_count);
}

static void blend(uint32_t *px, const uint8_t *s, int alpha) {
    int a = s[3] * alpha / 255;
    if (!a) return;
    uint32_t d = *px;
    int r = (s[0] * a + (int)(d & 0xff) * (255 - a)) / 255, g = (s[1] * a + (int)(d >> 8 & 0xff) * (255 - a)) / 255,
        b = (s[2] * a + (int)(d >> 16 & 0xff) * (255 - a)) / 255;
    *px = 0xff000000u | (uint32_t)b << 16 | (uint32_t)g << 8 | (uint32_t)r;
}

/* An image (iw x ih RGBA) into the rectangle centred on cx, cy, sized pw x ph, in the window buffer */
static void blit(ANativeWindow_Buffer *buf, const uint8_t *rgba, int iw, int ih, float cx, float cy, float pw, float ph,
                 int alpha) {
    int x0 = (int)(cx - pw / 2), y0 = (int)(cy - ph / 2), w = (int)pw, h = (int)ph;
    if (w <= 0 || h <= 0) return;
    for (int y = y0 < 0 ? 0 : y0; y < y0 + h && y < buf->height; y++) {
        uint32_t *row = (uint32_t *)buf->bits + (size_t)y * buf->stride;
        const uint8_t *src = rgba + (size_t)((y - y0) * ih / h) * iw * 4;
        for (int x = x0 < 0 ? 0 : x0; x < x0 + w && x < buf->width; x++) blend(&row[x], src + (x - x0) * iw / w * 4, alpha);
    }
}

static void draw_touch(ANativeWindow_Buffer *buf) {
    if (!touch_enabled || (touch_hide_with_pad && pad_used)) return;
    float W = (float)buf->width, H = (float)buf->height;
    for (int i = 0; i < control_count; i++) {
        Control *c = &controls[i];
        float cx = c->x * W, cy = c->y * H, pw = c->w * H, ph = c->h * H;
        blit(buf, c->rgba, c->img_w, c->img_h, cx, cy, pw, ph, c->pressed ? c->alpha_pressed : c->alpha);
        if (c->kind == 1 && c->pressed) { /* the knob, where the finger pushes it */
            static uint8_t knob[32 * 32 * 4];
            if (!knob[16 * 128 + 64 + 3])
                for (int y = 0; y < 32; y++)
                    for (int x = 0; x < 32; x++) {
                        int dx = x * 2 - 31, dy = y * 2 - 31;
                        if (dx * dx + dy * dy <= 31 * 31) { uint8_t *p = &knob[(y * 32 + x) * 4]; p[0] = p[1] = p[2] = 240; p[3] = 255; }
                    }
            blit(buf, knob, 32, 32, cx + c->dx * pw / 2, cy + c->dy * ph / 2, pw * 0.4f, ph * 0.4f, c->alpha_pressed);
        }
    }
}

static void draw(const uint8_t *rgb, int w, int h) {
    STORE(&drawing, 1);
    ANativeWindow *win = LOAD(&window);
    if (!win) { STORE(&drawing, 0); return; }
    int ww = ANativeWindow_getWidth(win), wh = ANativeWindow_getHeight(win);
    if (ww <= 0 || wh <= 0) { STORE(&drawing, 0); return; }
    /* a buffer of the window's shape, 480 high (the compositor scales it to the screen), the picture 4:3 inside it */
    int bh = 480, bw = 480 * ww / wh;
    if (bw < 640) { bw = 640; bh = 640 * wh / ww; }
    if (bw != geometry_w || bh != geometry_h) {
        ANativeWindow_setBuffersGeometry(win, bw, bh, WINDOW_FORMAT_RGBX_8888);
        geometry_w = bw;
        geometry_h = bh;
    }
    ANativeWindow_Buffer buf;
    if (ANativeWindow_lock(win, &buf, NULL) == 0) {
        int dh = bh < bw * 3 / 4 ? bh : bw * 3 / 4, dw = dh * 4 / 3;
        int x0 = (buf.width - dw) / 2, y0 = (buf.height - dh) / 2;
        for (int y = 0; y < buf.height; y++) {
            uint32_t *row = (uint32_t *)buf.bits + (size_t)y * buf.stride;
            if (y < y0 || y >= y0 + dh) { memset(row, 0, (size_t)buf.width * 4); continue; }
            const uint8_t *src = rgb + (size_t)((y - y0) * h / dh) * w * 3;
            for (int x = 0; x < buf.width; x++) {
                if (x < x0 || x >= x0 + dw) { row[x] = 0xff000000u; continue; }
                const uint8_t *s = src + (size_t)((x - x0) * w / dw) * 3;
                row[x] = 0xff000000u | (uint32_t)s[2] << 16 | (uint32_t)s[1] << 8 | s[0];
            }
        }
        draw_touch(&buf);
        ANativeWindow_unlockAndPost(win);
    }
    STORE(&drawing, 0);
}

/* ---------------------------------------------------------------- the sound */

#define RING 16384 /* stereo frames, a power of two: about a third of a second */
static short ring[RING * 2];
static uint32_t ring_start, ring_end; /* frames read and written, ever: one writer (the reader), one reader (AAudio) */
static AAudioStream *stream;
static int audio_hz;

static int fill(AAudioStream *s, void *user, void *data, int32_t frames) {
    (void)s; (void)user;
    short *out = data;
    uint32_t start = LOAD(&ring_start), end = LOAD(&ring_end);
    for (int i = 0; i < frames; i++) {
        if (start != end) {
            out[i * 2] = ring[(start % RING) * 2];
            out[i * 2 + 1] = ring[(start % RING) * 2 + 1];
            start++;
        } else out[i * 2] = out[i * 2 + 1] = 0; /* the game fell behind: silence */
    }
    STORE(&ring_start, start);
    return 0; /* AAUDIO_CALLBACK_RESULT_CONTINUE */
}

static void play(const short *lr, uint32_t frames, int hz) {
    if (!audio_hz) {
        AAudioStreamBuilder *b;
        audio_hz = -1;
        if (AAudio_createStreamBuilder(&b) == 0) {
            AAudioStreamBuilder_setSampleRate(b, hz);
            AAudioStreamBuilder_setChannelCount(b, 2);
            AAudioStreamBuilder_setFormat(b, AAUDIO_FORMAT_PCM_I16);
            AAudioStreamBuilder_setPerformanceMode(b, AAUDIO_PERFORMANCE_MODE_LOW_LATENCY);
            AAudioStreamBuilder_setDataCallback(b, fill, NULL);
            if (AAudioStreamBuilder_openStream(b, &stream) == 0 && AAudioStream_requestStart(stream) == 0) audio_hz = hz;
            else LOG("AAudio didn't open: playing without sound");
            AAudioStreamBuilder_delete(b);
        }
    }
    if (audio_hz <= 0) return;
    uint32_t end = ring_end;
    for (uint32_t i = 0; i < frames; i++, end++) {
        if (end - LOAD(&ring_start) >= RING) break; /* too far ahead: drop the rest */
        ring[(end % RING) * 2] = lr[i * 2];
        ring[(end % RING) * 2 + 1] = lr[i * 2 + 1];
    }
    STORE(&ring_end, end);
}

/* ---------------------------------------------------------------- what the game sends */

static int read_all(int fd, void *data, size_t n) {
    uint8_t *p = data;
    while (n) {
        ssize_t r = read(fd, p, n);
        if (r <= 0) return 0;
        p += r; n -= (size_t)r;
    }
    return 1;
}

static void *read_game(void *unused) {
    (void)unused;
    uint8_t *payload = NULL;
    size_t room = 0;
    for (;;) {
        uint8_t head[9];
        if (!read_all(frames_fd, head, sizeof head)) break;
        uint32_t a, b;
        memcpy(&a, head + 1, 4);
        memcpy(&b, head + 5, 4);
        size_t n = head[0] == 'F' ? (size_t)a * b * 3 : head[0] == 'A' ? (size_t)a * 4 : 0;
        if (!n || n > 64u << 20) break;
        if (n > room) { free(payload); payload = malloc(n); room = payload ? n : 0; if (!payload) break; }
        if (!read_all(frames_fd, payload, n)) break;
        if (head[0] == 'F') draw(payload, (int)a, (int)b);
        else play((const short *)payload, a, (int)b);
    }
    free(payload);
    LOG("the game ended: its log is play.log in the app's files");
    ANativeActivity_finish(activity);
    return NULL;
}

/* ---------------------------------------------------------------- the buttons */

enum { K_BACK = 4, K_UP = 19, K_DOWN = 20, K_LEFT = 21, K_RIGHT = 22, K_A = 96, K_B = 97, K_X = 99, K_Y = 100,
       K_L1 = 102, K_R1 = 103, K_L2 = 104, K_R2 = 105, K_START = 108, K_SELECT = 109 };
static uint32_t keys; /* one bit a slot below */
static const int key_codes[] = {K_UP, K_DOWN, K_LEFT, K_RIGHT, K_A, K_B, K_X, K_Y, K_L1, K_R1, K_L2, K_R2, K_START,
                                K_SELECT};
enum { S_UP, S_DOWN, S_LEFT, S_RIGHT, S_A, S_B, S_X, S_Y, S_L1, S_R1, S_L2, S_R2, S_START, S_SELECT };
static float axis_x, axis_y, axis_cx, axis_cy, hat_x, hat_y, trig_l, trig_r;
static uint8_t last_sent[4] = {1, 2, 3, 4};
#define KEY(s) (keys >> (s) & 1)

static void send_buttons(void) {
    int up = KEY(S_UP) || hat_y < -0.5f, down = KEY(S_DOWN) || hat_y > 0.5f;
    int left = KEY(S_LEFT) || hat_x < -0.5f, right = KEY(S_RIGHT) || hat_x > 0.5f;
    uint16_t b = 0;
    b |= touch_mask;
    if (KEY(S_A)) b |= 0x8000;
    if (KEY(S_B) || KEY(S_X) || KEY(S_Y)) b |= 0x4000;
    if (KEY(S_L2) || KEY(S_R2) || trig_l > 0.5f || trig_r > 0.5f) b |= 0x2000;
    if (KEY(S_START)) b |= 0x1000;
    if (up) b |= 0x0800;
    if (down) b |= 0x0400;
    if (left) b |= 0x0200;
    if (right) b |= 0x0100;
    if (KEY(S_L1)) b |= 0x0020;
    if (KEY(S_R1)) b |= 0x0010;
    if (axis_cy < -0.5f) b |= 0x0008;                  /* C-up */
    if (axis_cy > 0.5f || KEY(S_SELECT)) b |= 0x0004;  /* C-down */
    if (axis_cx < -0.5f) b |= 0x0002;                  /* C-left */
    if (axis_cx > 0.5f) b |= 0x0001;                   /* C-right */
    float fx = axis_x * 80, fy = -axis_y * 80;
    if (left) fx = -80; else if (right) fx = 80;
    if (up) fy = 80; else if (down) fy = -80;
    if (touch_stick) { fx = touch_x * 80; fy = -touch_y * 80; }
    if (fx > -6 && fx < 6) fx = 0; /* the stick's dead zone */
    if (fy > -6 && fy < 6) fy = 0;
    uint8_t state[4] = {(uint8_t)b, (uint8_t)(b >> 8), (uint8_t)(int8_t)fx, (uint8_t)(int8_t)fy};
    if ((state[0] == last_sent[0] && state[1] == last_sent[1] && state[2] == last_sent[2] && state[3] == last_sent[3])
        || buttons_fd < 0) return;
    memcpy(last_sent, state, 4);
    send(buttons_fd, state, 4, MSG_NOSIGNAL);
}

/* Every finger on the screen, against every control: what's pressed and where the sticks are pushed */
static void touched(AInputEvent *ev) {
    int action = AMotionEvent_getAction(ev), kind = action & 0xff, lifted = -1;
    size_t n = AMotionEvent_getPointerCount(ev);
    if (kind == 1 || kind == 3) n = 0;                                   /* UP, CANCEL: no finger left */
    if (kind == 6) lifted = AMotionEvent_getPointerId(ev, (size_t)(action >> 8 & 0xff)); /* POINTER_UP */
    pad_used = 0;
    float H = screen_h > 0 ? screen_h : 1, W = screen_w > 0 ? screen_w : 1;
    uint16_t mask = 0;
    int stick = 0;
    float sx = 0, sy = 0;
    for (int i = 0; i < control_count; i++) controls[i].pressed = 0;
    for (int i = 0; i < control_count; i++) { /* a stick or d-pad lets go when its finger does */
        Control *c = &controls[i];
        int kept = 0;
        for (size_t p = 0; p < n; p++)
            if (AMotionEvent_getPointerId(ev, p) == c->pointer && c->pointer != lifted) kept = 1;
        if (!kept) c->pointer = -1;
    }
    for (size_t p = 0; p < n; p++) {
        int id = AMotionEvent_getPointerId(ev, p);
        if (id == lifted) continue;
        float tx = AMotionEvent_getX(ev, p), ty = AMotionEvent_getY(ev, p);
        int held = 0;
        for (int i = 0; i < control_count; i++) if (controls[i].pointer == id) held = 1;
        for (int i = 0; i < control_count; i++) {
            Control *c = &controls[i];
            float cx = c->x * W, cy = c->y * H, hw = c->w * H / 2, hh = c->h * H / 2;
            float dx = (tx - cx) / hw, dy = (ty - cy) / hh;
            if (c->kind == 0) {
                if (!held && dx >= -1.1f && dx <= 1.1f && dy >= -1.1f && dy <= 1.1f) { c->pressed = 1; mask |= c->mask; }
                continue;
            }
            if (c->pointer == -1 && !held && (kind == 0 || kind == 5) && dx >= -1 && dx <= 1 && dy >= -1 && dy <= 1)
                c->pointer = id, held = 1;
            if (c->pointer != id) continue;
            if (dx > 1) dx = 1; if (dx < -1) dx = -1; if (dy > 1) dy = 1; if (dy < -1) dy = -1;
            c->pressed = 1;
            if (c->kind == 1) { c->dx = dx; c->dy = dy; stick = 1; sx = dx; sy = dy; continue; }
            float ax = dx > 0.35f ? 1 : dx < -0.35f ? -1 : 0, ay = dy > 0.35f ? 1 : dy < -0.35f ? -1 : 0;
            c->dx = ax; c->dy = ay;
            if (c->output == 1) { if (ax || ay) { stick = 1; sx = ax; sy = ay; } }
            else mask |= (ay < 0 ? 0x0800 : 0) | (ay > 0 ? 0x0400 : 0) | (ax < 0 ? 0x0200 : 0) | (ax > 0 ? 0x0100 : 0);
        }
    }
    touch_mask = mask;
    touch_stick = stick;
    touch_x = sx;
    touch_y = sy;
    send_buttons();
}

static int handle(AInputEvent *ev) {
    int type = AInputEvent_getType(ev);
    if (type == AINPUT_EVENT_TYPE_KEY) {
        int code = AKeyEvent_getKeyCode(ev), action = AKeyEvent_getAction(ev);
        if (code == K_BACK) {
            if (action == AKEY_EVENT_ACTION_UP) ANativeActivity_finish(activity);
            return 1;
        }
        for (unsigned i = 0; i < sizeof key_codes / sizeof *key_codes; i++)
            if (key_codes[i] == code) {
                pad_used = 1;
                if (action == AKEY_EVENT_ACTION_DOWN) keys |= 1u << i;
                else if (action == AKEY_EVENT_ACTION_UP) keys &= ~(1u << i);
                send_buttons();
                return 1;
            }
        return 0;
    }
    if (type == AINPUT_EVENT_TYPE_MOTION && AInputEvent_getSource(ev) & 0x2) { /* SOURCE_CLASS_POINTER: a finger */
        touched(ev);
        return 1;
    }
    if (type == AINPUT_EVENT_TYPE_MOTION) {
        pad_used = 1;
        axis_x = AMotionEvent_getAxisValue(ev, 0, 0);    /* AXIS_X */
        axis_y = AMotionEvent_getAxisValue(ev, 1, 0);    /* AXIS_Y */
        axis_cx = AMotionEvent_getAxisValue(ev, 11, 0);  /* AXIS_Z: the right stick */
        axis_cy = AMotionEvent_getAxisValue(ev, 14, 0);  /* AXIS_RZ */
        hat_x = AMotionEvent_getAxisValue(ev, 15, 0);    /* AXIS_HAT_X: a d-pad sent as a hat */
        hat_y = AMotionEvent_getAxisValue(ev, 16, 0);
        trig_l = AMotionEvent_getAxisValue(ev, 17, 0);   /* AXIS_LTRIGGER */
        trig_r = AMotionEvent_getAxisValue(ev, 18, 0);
        send_buttons();
        return 1;
    }
    return 0;
}

static AInputQueue *queue;
static ALooper *input_looper;
static int input_stop;
static pthread_t input_thread;

static void *read_input(void *q) {
    AInputQueue *qu = q;
    ALooper *looper = ALooper_prepare(0);
    AInputQueue_attachLooper(qu, looper, 1, NULL, NULL);
    STORE(&input_looper, looper);
    while (!LOAD(&input_stop)) {
        int fd, events;
        void *data;
        ALooper_pollOnce(100, &fd, &events, &data);
        AInputEvent *ev;
        while (AInputQueue_getEvent(qu, &ev) >= 0) {
            if (AInputQueue_preDispatchEvent(qu, ev)) continue;
            AInputQueue_finishEvent(qu, ev, handle(ev));
        }
    }
    AInputQueue_detachLooper(qu);
    return NULL;
}

/* ---------------------------------------------------------------- the activity */

typedef struct { int32_t left, top, right, bottom; } ARect;
static void on_content_rect(ANativeActivity *a, const void *r) {
    (void)a;
    const ARect *rect = r;
    screen_w = (float)(rect->right - rect->left);
    screen_h = (float)(rect->bottom - rect->top);
}

static void on_window_created(ANativeActivity *a, ANativeWindow *w) {
    (void)a;
    geometry_w = geometry_h = 0;
    if (screen_w <= 0) { screen_w = (float)ANativeWindow_getWidth(w); screen_h = (float)ANativeWindow_getHeight(w); }
    STORE(&window, w);
}

static void on_window_destroyed(ANativeActivity *a, ANativeWindow *w) {
    (void)a; (void)w;
    STORE(&window, (ANativeWindow *)NULL);
    while (LOAD(&drawing)) usleep(500); /* the window is gone once this returns */
}

static void on_queue_created(ANativeActivity *a, AInputQueue *q) {
    (void)a;
    queue = q;
    STORE(&input_stop, 0);
    pthread_create(&input_thread, NULL, read_input, q);
}

static void on_queue_destroyed(ANativeActivity *a, AInputQueue *q) {
    (void)a; (void)q;
    STORE(&input_stop, 1);
    ALooper *looper = LOAD(&input_looper);
    if (looper) ALooper_wake(looper);
    pthread_join(input_thread, NULL);
    STORE(&input_looper, (ALooper *)NULL);
    queue = NULL;
}

static void on_pause(ANativeActivity *a) {
    (void)a;
    if (game > 0) kill(game, SIGSTOP); /* the game waits while the app is in the background */
    if (stream) AAudioStream_requestPause(stream);
}

static void on_resume(ANativeActivity *a) {
    (void)a;
    if (game > 0) kill(game, SIGCONT);
    if (stream) AAudioStream_requestStart(stream);
}

static void on_destroy(ANativeActivity *a) {
    (void)a;
    if (game > 0) {
        kill(game, SIGCONT);
        kill(game, SIGTERM); /* its EEPROM is written as the game writes it, so its saves are kept */
        for (int i = 0; i < 50 && waitpid(game, NULL, 1) == 0; i++) usleep(10000);
        kill(game, SIGKILL);
        waitpid(game, NULL, 0);
    }
    if (stream) AAudioStream_close(stream);
    _exit(0); /* a fresh process for the next start: nothing of this one's state carries over */
}

__attribute__((visibility("default"))) void ANativeActivity_onCreate(ANativeActivity *a, void *saved, size_t size) {
    (void)saved; (void)size;
    activity = a;
    a->callbacks->onNativeWindowCreated = on_window_created;
    a->callbacks->onNativeWindowDestroyed = on_window_destroyed;
    a->callbacks->onInputQueueCreated = on_queue_created;
    a->callbacks->onInputQueueDestroyed = on_queue_destroyed;
    a->callbacks->onPause = on_pause;
    a->callbacks->onResume = on_resume;
    a->callbacks->onDestroy = on_destroy;
    a->callbacks->onContentRectChanged = on_content_rect;
    ANativeActivity_setWindowFlags(a, AWINDOW_FLAG_KEEP_SCREEN_ON | AWINDOW_FLAG_FULLSCREEN, 0);
    if (game > 0) return;
    start_game();
    if (game > 0) pthread_create(&reader, NULL, read_game, NULL);
}
