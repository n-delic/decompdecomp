"""The port's splash screen (port/wasm/splash.py, window/splash.h, web/splash.js): a card of the project's own words or
picture, never a third party's logo, shown before the game starts or over its boot logos, with "Original" the default."""
import base64
import json
import shutil
import struct
import subprocess
import sys
from pathlib import Path

import pytest

from decompnet.network import NetworkError
from decompnet.port.wasm import ios, options, retroid, splash, steamdeck, touch, web

KIT = Path(__file__).resolve().parent.parent / "src" / "decompnet" / "consoles" / "n64" / "port_wasm"


def _picture(w, h, rgba):
    return "data:image/png;base64," + base64.b64encode(touch.encode_png(w, h, rgba)).decode()


def test_the_default_is_the_games_own_logos_and_nothing_is_made():
    assert options.defaults()["splash"] == "ORIGINAL"
    assert options.splash_files(None, "Rally") == {} and options.splash_files({"splash": "ORIGINAL"}, "Rally") == {}


def test_a_picture_must_be_a_small_readable_png():
    good = _picture(2, 2, bytes(16))
    assert splash.check_image(good) == good and splash.check_image("") == ""
    for bad in ("data:image/svg+xml;base64,AAAA", "javascript:alert(1)", "data:image/png;base64,AAAA", 5,
                "data:image/png;base64," + "A" * (splash.MAX_IMAGE + 1)):
        with pytest.raises(NetworkError):
            splash.check_image(bad)


def test_the_words_are_kept_short_and_the_choices_checked():
    kept = options.normalize({"splash": "BEFORE", "splash_text": "  A   plain\ncard " + "x" * 200, "splash_seconds": "5"})
    assert kept["splash_text"].startswith("A plain card xxx") and len(kept["splash_text"]) == 60 and kept["splash_seconds"] == "5"
    with pytest.raises(NetworkError):
        options.normalize({"splash": "ALWAYS"})
    with pytest.raises(NetworkError):
        options.normalize({"splash_text": 7})
    # the words and the picture travel inside the card's picture, not in the files the players' menus read
    assert "splash_text" not in options.for_web(kept) and "splash_image" not in options.for_web(kept)
    assert options.for_web(kept)["splash"] == "BEFORE"
    assert "splash" not in options.for_window(kept)


def test_the_text_card_is_drawn_from_the_built_in_font_in_three_colours_and_wraps():
    w, h, rgba = splash.text_card("The Great Port of a Game with a Very Long Title Indeed")
    assert (w, h, len(rgba)) == (640, 480, 640 * 480 * 4)
    colours = {tuple(rgba[i:i + 3]) for i in range(0, len(rgba), 4)}
    assert colours == {splash.BACKGROUND, splash.INK, splash.ACCENT}  # nothing else: no logo, no art
    ink_rows = {i // 4 // 640 for i in range(0, len(rgba), 4) if tuple(rgba[i:i + 3]) == splash.INK}
    assert max(ink_rows) - min(ink_rows) > 60                      # more than one line
    assert splash.text_card("a")[2] != splash.text_card("b")[2]
    assert splash.text_card("")[2] == splash.text_card("game")[2]  # nothing written: "GAME", never an empty frame
    splash.text_card("日本語 émoji ☃")                              # what the font lacks is blank, not an error


def test_a_picture_is_fitted_never_cropped_or_stretched_on_black():
    red = bytes((255, 0, 0, 255, 0, 255, 0, 255))        # a 2 x 1 picture: red, green
    w, h, rgba = splash.image_card(touch.encode_png(2, 1, red))
    assert (w, h) == (640, 480)
    at = lambda x, y: tuple(rgba[(y * 640 + x) * 4:(y * 640 + x) * 4 + 4])
    assert at(0, 0) == (0, 0, 0, 255) and at(639, 479) == (0, 0, 0, 255)  # bars above and below
    assert at(100, 240) == (255, 0, 0, 255) and at(540, 240) == (0, 255, 0, 255)
    clear = splash.image_card(touch.encode_png(1, 1, bytes((200, 100, 50, 0))))[2]
    assert tuple(clear[(240 * 640 + 320) * 4:(240 * 640 + 320) * 4 + 4]) == (0, 0, 0, 255)  # transparency shows black


def test_the_export_files_say_what_the_window_reads():
    files = options.splash_files({"splash": "INSTEAD", "splash_seconds": "5", "splash_text": "Hello"}, "Rally")
    assert touch.decode_png(files["png"])[:2] == (640, 480)
    data = files["window"]
    assert data[:4] == b"DDSP" and struct.unpack("<III", data[4:16]) == (2, 50, 0) and len(data) == 16 + 640 * 480 * 4
    assert options.splash_files({"splash": "BEFORE"}, "Rally")["window"][4:8] == struct.pack("<I", 1)
    image = _picture(1, 1, bytes((9, 9, 9, 255)))
    chosen = options.splash_files({"splash": "BEFORE", "splash_image": image, "splash_text": "words"}, "Rally")
    assert chosen["window"][16 + (240 * 640 + 320) * 4:][:3] == bytes((9, 9, 9))  # the picture wins over the words


def test_each_export_carries_the_card_where_its_player_reads_it(tmp_path):
    files = options.splash_files({"splash": "BEFORE"}, "Rally 64")
    browser = tmp_path / "browser"
    browser.mkdir()
    for name in ("index.html", "play.js", "splash.js", "settings.js", "build.json"):
        (browser / name).write_text("{}" if name.endswith(".json") else name)
    out = web.export(browser, tmp_path / "web", options={"splash": "BEFORE"}, splash=files["png"])
    assert (out / "splash.png").read_bytes() == files["png"] and (out / "splash.js").is_file()
    assert json.loads((out / "options.json").read_text())["splash"] == "BEFORE"
    assert not (web.export(browser, tmp_path / "plain", options={}) / "splash.png").exists()
    ios.package(browser, tmp_path / "ios", "Rally 64", options={}, splash=files["png"])
    assert (tmp_path / "ios" / "Game" / "Web" / "splash.png").read_bytes() == files["png"]
    program = tmp_path / "game"
    program.write_bytes(b"\x7fELF")
    for module in (steamdeck, retroid):
        dest = module.package(program, tmp_path / module.__name__, "RALLY 64", options={}, splash=files["window"])
        found = list(dest.rglob("splash.bin"))
        assert len(found) == 1 and found[0].read_bytes() == files["window"]
        launch = next(dest.rglob("launch.sh" if module is steamdeck else "*.sh")).read_text()
        assert 'PORT_SPLASH="$DIR/splash.bin"' in launch
    assert "splash.bin" not in "".join(p.name for p in steamdeck.package(program, tmp_path / "none", "R", options={}).rglob("*"))
    assert 'setenv("PORT_SPLASH"' in (KIT / "live.c").read_text()  # the Mac app's own file, beside port.env


# ---------------------------------------------------------------- the page, under node

@pytest.mark.skipif(shutil.which("node") is None, reason="needs node")
def test_the_page_plans_and_shows_the_card_and_any_key_skips_it():
    script = f'''
import {{ splashPlan, showSplash }} from "{(KIT / "web" / "splash.js").as_uri()}";
const plans = [splashPlan(null), splashPlan({{ splash: "ORIGINAL" }}), splashPlan({{ splash: "BEFORE", splash_seconds: "5" }}),
  splashPlan({{ splash: "INSTEAD" }}), splashPlan({{ splash: "BEFORE", splash_seconds: "900" }})];
const el = () => ({{ children: [], style: {{}}, attrs: {{}}, removed: false, setAttribute(k, v) {{ this.attrs[k] = v; }}, append(...c) {{ this.children.push(...c); }}, remove() {{ this.removed = true; }} }});
const make = () => {{
  const doc = {{ body: el(), createElement: () => el() }}, listeners = {{}}, timers = {{ pending: null, cleared: 0 }};
  const win = {{ addEventListener: (k, f) => {{ listeners[k] = f; }}, removeEventListener: (k) => {{ delete listeners[k]; }} }};
  const t = {{ set: (f, ms) => {{ timers.pending = [f, ms]; return 1; }}, clear: () => {{ timers.cleared++; }} }};
  return {{ doc, win, listeners, timers, t }};
}};
const a = make();
const shown = showSplash(a.doc, a.win, plans[2], a.t);
const cover = a.doc.body.children[0];
const before = [cover.id, cover.children[0].src, a.timers.pending[1], Object.keys(a.listeners).sort()];
a.listeners.keydown();                      // a key skips it
await shown.done;
const afterKey = [cover.removed, Object.keys(a.listeners).length, a.timers.cleared];
const b = make();
const timed = showSplash(b.doc, b.win, plans[3], b.t);
b.timers.pending[0]();                      // the time is up
await timed.done;
timed.skip();                               // a second skip does nothing
console.log(JSON.stringify({{ plans, before, afterKey, timedGone: b.doc.body.children[0].removed }}));'''
    done = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    out = json.loads(done.stdout)
    assert out["plans"][:2] == [None, None]
    assert out["plans"][2] == {"mode": "BEFORE", "ms": 5000, "src": "splash.png"}
    assert out["plans"][3]["ms"] == 3000 and out["plans"][4]["ms"] == 60000   # a missing length is 3 s; no more than a minute
    assert out["before"] == ["splash", "splash.png", 5000, ["keydown", "pointerdown"]]
    assert out["afterKey"] == [True, 0, 1] and out["timedGone"] is True


def test_the_page_starts_the_game_after_a_splash_before_it_and_covers_the_logos_over_it():
    play = (KIT / "web" / "play.js").read_text()
    before = play.index('splash.mode === "BEFORE"')
    assert before < play.index("const running = await start({")                      # nothing starts until the card has gone
    assert play.index('splash.mode === "INSTEAD"') > play.index("const running = await start({")  # the game runs underneath


# ---------------------------------------------------------------- the window, under a C compiler

C_LOAD = r'''
#include "%s"
#include <assert.h>
int main(int argc, char **argv) {
    (void)argc;
    PortSplash s;
    assert(sp_load(argv[1], &s) && s.mode == SP_BEFORE && s.tenths == 30 && s.rgba[0] == 1 && s.rgba[SP_W * SP_H * 4 - 1] == 255);
    assert(!sp_load(argv[2], &s) && !sp_load(argv[3], &s) && !sp_load(argv[4], &s) && !sp_load(argv[5], &s));
    assert(!sp_load("/nonexistent", &s) && !sp_load(NULL, &s) && !sp_load("", &s));
    return 0;
}
'''

C_WINDOW = r'''
#include "%s"
#include <assert.h>
static uint64_t ticks;
static int events, presents, shows, key_at = -1, waits;
static void *drawn[16]; static int ndrawn;
static uint64_t clock_ns(void) { return ticks; }
static bool clear(void *r) { (void)r; return true; }
static bool draw(void *r, void *t, const void *a, const void *b) { (void)r; (void)a; (void)b; drawn[ndrawn++ %% 16] = t; return true; }
static bool present(void *r) { (void)r; presents++; return true; }
static bool update(void *t, const void *r, const void *p, int pitch) { (void)t; (void)r; (void)p; (void)pitch; return true; }
static void *create(void *r, uint32_t f, int a, int w, int h) { (void)r; (void)f; (void)a; (void)w; (void)h; return (void *)0x77; }
static bool wait_event(SdlEvent *e, int32_t ms) {          /* each wait is 16 ms of the clock; a key arrives at the chosen wait */
    ticks += (uint64_t)ms * 1000000ULL;
    if (waits++ == key_at) { memset(e, 0, sizeof *e); e->type = SDL_EVENT_KEY_DOWN; return true; }
    return false;
}
static int press;
static bool poll(SdlEvent *e) {
    if (!press) return false;
    press = 0; memset(e, 0, sizeof *e); e->type = SDL_EVENT_KEY_DOWN; e->bytes[EV_KEY_REPEAT] = 0;
    return true;
}
static bool set_title(void *w, const char *t) { (void)w; (void)t; return true; }
static const uint8_t *keys(int *n) { static uint8_t k[256]; (void)n; return k; }
int main(int argc, char **argv) {
    (void)argc;
    sdl.GetTicksNS = clock_ns; sdl.RenderClear = clear; sdl.RenderTexture = draw; sdl.RenderPresent = present;
    sdl.UpdateTexture = update; sdl.CreateTexture = create; sdl.WaitEventTimeout = wait_event; sdl.PollEvent = poll;
    sdl.GetKeyboardState = keys; sdl.SetWindowTitle = set_title;
    renderer = (void *)1;
    /* BEFORE: shown for its length (1 s here), the game's own picture never drawn meanwhile */
    setenv("PORT_SPLASH", argv[1], 1);
    ticks = 5000000000ULL;
    splash_begin();
    assert(splash_texture == (void *)0x77 && splash.mode == SP_BEFORE && splash_until == 0 && splash.rgba == NULL);
    assert(ticks >= 6000000000ULL && ticks < 6100000000ULL && presents >= 60 && presents <= 64);
    assert(texture == NULL);
    /* any key ends it at once */
    presents = 0; waits = 0; key_at = 3; ticks = 5000000000ULL;
    splash_wait();
    assert(presents == 4 && waits == 4);
    /* INSTEAD: the game is not held; its picture is covered until the time is up, and any key ends the cover */
    splash.mode = SP_INSTEAD; texture = (void *)0x55; ndrawn = 0;
    ticks = 9000000000ULL; splash_until = ticks + 30000000ULL;
    draw_picture(ticks, 0);
    assert(drawn[0] == (void *)0x77 && ndrawn == 1);           /* the card, not the game's texture */
    draw_picture(ticks + 40000000ULL, 0);
    assert(splash_until == 0 && drawn[1] == (void *)0x55);     /* over: the game's picture */
    splash_until = ticks + 30000000ULL;
    press = 1;                                                  /* a key in the middle of the cover */
    port_sdl_pump();
    assert(splash_until == 0);
    /* a build with no splash file shows nothing and keeps nothing */
    splash_texture = NULL; splash_until = 0; presents = 0;
    setenv("PORT_SPLASH", "/nonexistent/splash.bin", 1);
    splash_begin();
    assert(splash_texture == NULL && splash_until == 0 && presents == 0);
    return 0;
}
'''


def _splash_bin(path, mode=1, tenths=30, magic=b"DDSP", size=640 * 480 * 4):
    pixels = bytearray(size)
    if size:
        pixels[0] = 1
        pixels[-1] = 255
    path.write_bytes(magic + struct.pack("<III", mode, tenths, 0) + bytes(pixels))
    return path


def _cc(tmp_path, source, args, name):
    cc = shutil.which("cc") or shutil.which("clang")
    if not cc:
        pytest.skip("needs a C compiler")
    file = tmp_path / f"{name}.c"
    file.write_text(source)
    program = tmp_path / name
    done = subprocess.run([cc, "-Wall", "-Wextra", "-o", str(program), str(file), "-lpthread",
                           *([] if sys.platform == "darwin" else ["-ldl"])], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    done = subprocess.run([str(program), *map(str, args)], capture_output=True, text=True)
    assert done.returncode == 0, done.stdout + done.stderr


def test_the_window_reads_only_a_splash_file_that_is_one(tmp_path):
    good = _splash_bin(tmp_path / "good.bin")
    bad = [_splash_bin(tmp_path / "magic.bin", magic=b"XXXX"), _splash_bin(tmp_path / "mode.bin", mode=7),
           _splash_bin(tmp_path / "long.bin", tenths=6000), _splash_bin(tmp_path / "short.bin", size=100)]
    (tmp_path / "extra.bin").write_bytes(good.read_bytes() + b"x")
    bad[3] = tmp_path / "extra.bin"
    _cc(tmp_path, C_LOAD % (KIT / "window" / "splash.h"), [good, *bad], "load")


@pytest.mark.skipif(sys.platform == "win32", reason="the window code is SDL3 on macOS and Linux")
def test_the_window_holds_the_game_for_a_before_splash_and_covers_it_for_an_instead_splash(tmp_path):
    _cc(tmp_path, C_WINDOW % (KIT / "window" / "sdl.c"), [_splash_bin(tmp_path / "s.bin", tenths=10)], "window")
