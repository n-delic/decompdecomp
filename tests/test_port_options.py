"""Port options (port/wasm/options.py): the optional features of an exported N64 port, chosen once per project in the
Porting tab, carried by each export, and read by the players' settings menus. 60 fps here; the others as they land."""
import json
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from decompnet.network import NetworkError
from decompnet.port.wasm import export, ios, options, retroid, steamdeck, web, workflows

KIT = Path(__file__).resolve().parent.parent / "src" / "decompnet" / "consoles" / "n64" / "port_wasm"


class _Net:
    """The least of a project's store the options need: a settings table."""

    def __init__(self):
        db = sqlite3.connect(":memory:")
        db.row_factory = sqlite3.Row
        db.execute("CREATE TABLE settings(key TEXT PRIMARY KEY, value TEXT)")
        self.store = type("Store", (), {"one": lambda _, sql, *a: db.execute(sql, a).fetchone(), "tx": lambda _: db})()

    def project_row(self, slug, sync=True):
        return {"id": {"rally": 7, "other": 8}[slug]}

    def project_store(self, pid):
        return self.store


def test_every_option_is_off_until_chosen_and_a_bad_choice_is_refused():
    assert options.defaults()["fps60"] == "OFF"
    assert options.normalize(None) == options.defaults()
    assert options.normalize({"fps60": "ON", "nonsense": "x"}) == {**options.defaults(), "fps60": "ON"}
    with pytest.raises(NetworkError, match="60 fps"):
        options.normalize({"fps60": "MAYBE"})
    with pytest.raises(NetworkError):
        options.normalize(["fps60"])


def test_the_choice_is_kept_per_project():
    net = _Net()
    assert options.read(net, "rally") == options.defaults() and options.read_saved(net, "rally") is None
    assert options.save(net, "rally", {"fps60": "ON"})["fps60"] == "ON"
    assert options.read(net, "rally")["fps60"] == "ON"
    assert options.read(net, "other")["fps60"] == "OFF"


def test_the_two_files_a_player_build_reads():
    on = {**options.defaults(), "fps60": "ON"}
    choices = {k: v for k, v in on.items() if not k.startswith("splash_t") and k != "splash_image"}  # (the splash travels as its picture)
    assert options.for_web({"fps60": "ON"}) == {"version": 1, **choices}
    assert options.for_window({"fps60": "ON"}) == "".join(f"{row['key']}={on[row['key']]}\n" for row in options.menu_rows())
    assert "fps60=OFF\n" in options.for_window(None)


def test_each_option_is_a_row_the_card_can_draw_and_every_player_menu_has():
    for row in options.card():
        assert set(row) >= {"key", "label", "default", "hint", "applies"}
        assert row.get("kind") in ("text", "image") or row["default"] in row["values"]
    # the window build's menu (settings.h) and the browser's (settings.js) each have a row for it, starting off
    header = (KIT / "window" / "settings.h").read_text()
    script = (KIT / "web" / "settings.js").read_text()
    assert '"fps60"' in header and 'key: "fps60"' in script


def test_web_and_ios_exports_carry_options_json_and_none_without_them(tmp_path):
    browser = tmp_path / "browser"
    browser.mkdir()
    for name in ("index.html", "play.js", "pacing.js", "settings.js", "build.json"):
        (browser / name).write_text("{}" if name.endswith(".json") else name)
    out = web.export(browser, tmp_path / "web", options={"fps60": "ON"})
    assert json.loads((out / "options.json").read_text()) == options.for_web({"fps60": "ON"})
    assert (out / "pacing.js").is_file()  # the page imports it
    assert not (web.export(browser, tmp_path / "plain") / "options.json").exists()
    ios.package(browser, tmp_path / "ios", "Rally 64", options={"fps60": "ON"})
    assert json.loads((tmp_path / "ios" / "Game" / "Web" / "options.json").read_text())["fps60"] == "ON"


@pytest.mark.parametrize("module", [steamdeck, retroid])
def test_the_handheld_packs_carry_options_ini_and_their_launcher_reads_it(tmp_path, module):
    program = tmp_path / "game"
    program.write_bytes(b"\x7fELF")
    dest = module.package(program, tmp_path / "out", "RALLY 64", options={"fps60": "ON"})
    found = list(dest.rglob("options.ini"))
    assert len(found) == 1 and "fps60=ON\n" in found[0].read_text()
    launch = next(dest.rglob(("launch.sh" if module is steamdeck else "*.sh"))).read_text()
    assert 'PORT_OPTIONS="$DIR/options.ini"' in launch


def test_the_release_workflow_manifest_and_a_runner_export_carry_them(tmp_path, monkeypatch):
    net = _Net()
    options.save(net, "rally", {"fps60": "ON"})

    class Net(_Net):
        def _project(self, slug):
            return object()

        progress = type("P", (), {"view": staticmethod(lambda: __import__("contextlib").nullcontext())})()
    net2 = Net()
    options.save(net2, "rally", {"fps60": "ON"})
    monkeypatch.setattr("decompnet.app.sdk_assembly.ultralib_set_aside", lambda *_: {})
    monkeypatch.setattr(export, "_inspector_config", lambda *_: None)
    assert workflows.manifest(net2, "rally", {"rom": {}}, {"leave_out": [], "library_names": {}}, False)["options"] \
        == {**options.defaults(), "fps60": "ON"}
    save = tmp_path / "save"
    (save / "port" / "wasm").mkdir(parents=True)
    (save / "port" / "wasm" / "export.json").write_text(json.dumps({"console": "n64", "title": "R", "options": {"fps60": "ON"}}))
    seen = {}

    def make(repo, kind, dest, **kw):
        seen.update(kw)
        dest.mkdir(parents=True)
        return dest, dest / "index.html"
    monkeypatch.setattr(export, "make", make)
    export.export_from_save(save, "web", tmp_path / "out", log=lambda *_: None)
    assert seen["options"] == {"fps60": "ON"}


def test_what_checks_the_port_never_reads_the_options():
    """Check pictures, Check state and the lockstep runs drive the host through PORT_ variables and never see the export's
    files: nothing in what builds or runs them names the options, and the host (which they run) doesn't read them."""
    root = Path(__file__).resolve().parent.parent / "src" / "decompnet"
    for name in ("port/frame_compare.py", "port/state_log.py", "port/frame_scan.py", "port/wasm/play.py", "consoles/n64/port_wasm/host.c",
                 "consoles/n64/port_wasm/render.c"):
        text = (root / name).read_text()
        assert "options.json" not in text and "options.ini" not in text and "PORT_OPTIONS" not in text, name


# ---------------------------------------------------------------- the page and the window, under node and a C compiler

def _node(script: str):
    done = subprocess.run(["node", "--input-type=module", "-e",
                           f'import * as p from "{(KIT / "web" / "pacing.js").as_uri()}";\n'
                           f'import * as s from "{(KIT / "web" / "settings.js").as_uri()}";\n{script}'],
                          capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


@pytest.mark.skipif(shutil.which("node") is None, reason="needs node")
def test_the_page_weights_the_newest_frame_by_how_far_the_next_is_due():
    out = _node("""
const w = p.weight;
console.log(JSON.stringify([w(100, 0, 100), w(100, 80, 100), w(110, 80, 100), w(120, 80, 100), w(500, 80, 100), w(90, 80, 100), w(5, 9, 9)]));""")
    assert out == [1, 0, 0.5, 1, 1, 0, 1]  # no earlier frame; just arrived; half a frame on; due; late; early; no span


@pytest.mark.skipif(shutil.which("node") is None, reason="needs node")
def test_the_blender_draws_the_older_frame_then_the_newer_by_weight_and_forgets_a_size_change():
    out = _node("""
const log = [];
const canvases = [];
const make = (w, h) => { const c = { w, h, id: canvases.length, getContext: () => ({ createImageData: () => ({ data: new Uint8ClampedArray(w * h * 4) }), putImageData() {} }) }; canvases.push(c); return c; };
const b = p.blender(make);
const target = { globalAlpha: 1, drawImage(c) { log.push([c.id, target.globalAlpha]); } };
const rgb = new Uint8Array(3 * 4);
b.push(rgb, 2, 2, 100);
b.draw(target, 105);
b.push(rgb, 2, 2, 120);
b.draw(target, 130);            // half way through the 20 ms between frames
b.draw(target, 150);            // the next is late: the newest alone, held
b.push(rgb, 2, 2, 140);         // the frames take turns on two canvases
const turns = canvases.length;
b.push(rgb, 4, 4, 160);         // a new size: nothing to blend from
b.draw(target, 161);
console.log(JSON.stringify({ log, turns, size: b.size() }));""")
    log = out["log"]
    assert log[0] == [0, 1]                      # one frame: itself
    assert log[1] == [0, 1] and log[2] == [1, 0.5]   # blended: the older in full, the newer at half
    assert log[3] == [1, 1]                          # late: the newest alone, held
    assert out["turns"] == 2 and out["size"] == "4x4" and log[4] == [2, 1]  # a new size: a canvas of its own, nothing to blend


@pytest.mark.skipif(shutil.which("node") is None, reason="needs node")
def test_the_browser_menu_starts_60_fps_as_the_options_say_and_the_player_can_still_change_it():
    out = _node("""
const on = s.menuModel({}, { fps60: "ON" }), off = s.menuModel({}, {}), bad = s.menuModel({}, { fps60: "NOPE" });
const kept = s.menuModel({ fps60: "ON" }, {});   // the menu's own record doesn't keep it: the page's video choices do
console.log(JSON.stringify([on.get("fps60"), off.get("fps60"), bad.get("fps60"), kept.get("fps60"), "fps60" in on.kept()]));""")
    assert out == ["ON", "OFF", "OFF", "OFF", False]


C_PRESENT = r'''
#include "%s"
#include <assert.h>
int main(void) {
    assert(pr_weight(100, 0, 100) == 255);                 /* no earlier frame: the newest alone */
    assert(pr_weight(100, 80, 100) == 0);                  /* it just arrived */
    assert(pr_weight(90, 80, 100) == 0);                   /* (a clock behind the frame) */
    assert(pr_weight(110, 80, 100) == 127);                /* half a frame on */
    assert(pr_weight(120, 80, 100) == 255 && pr_weight(900, 80, 100) == 255);  /* due, then late: held */
    assert(pr_weight(5, 9, 9) == 255);                     /* no span between them */
    assert(pr_due(0, 0, 16000000) && !pr_due(10, 5, 16) && pr_due(21, 5, 16));
    assert(pr_interval(60) == 16666666 && pr_interval(144) == 6944444 && pr_interval(0) == 16666666 && pr_interval(9999) == 16666666);
    return 0;
}
'''

C_SETTINGS = r'''
#include "%s"
#include <assert.h>
int main(int argc, char **argv) {
    (void)argc;
    assert(ps_value("fps60") == 0 && ps_find("fps60")->fallback == 0);
    FILE *f = fopen(argv[1], "w");
    fputs("fps60=ON\nvolume=30\n", f);
    fclose(f);
    ps_options(argv[1]);                    /* the project's options: what the rows start as */
    assert(ps_value("fps60") == 1 && ps_find("fps60")->fallback == 1 && ps_find("volume")->fallback == 3);
    f = fopen(argv[2], "w");
    fputs("fps60=OFF\n", f);
    fclose(f);
    ps_load(argv[2]);                       /* the player's own file wins */
    assert(ps_value("fps60") == 0 && ps_find("fps60")->fallback == 1);
    ps_options("/nonexistent/options.ini"); /* no file: nothing changes */
    assert(ps_value("fps60") == 0);
    return 0;
}
'''

C_WINDOW = r'''
#include "%s"
#include <assert.h>
static uint64_t ticks;
static int creates, destroys, presents, draws, alpha_calls, last_alpha = -1, order[16], norder;
static void *textures[8];
static uint64_t clock_ns(void) { return ticks; }
static bool set_title(void *w, const char *t) { (void)w; (void)t; return true; }
static bool poll(SdlEvent *e) { (void)e; return false; }
static const uint8_t *keys(int *n) { static uint8_t k[256]; (void)n; return k; }
static bool clear(void *r) { (void)r; return true; }
static bool draw(void *r, void *t, const void *a, const void *b) { (void)r; (void)a; (void)b; order[norder++] = (int)(intptr_t)t; draws++; return true; }
static bool present(void *r) { (void)r; presents++; return true; }
static bool update(void *t, const void *r, const void *p, int pitch) { (void)t; (void)r; (void)p; (void)pitch; return true; }
static void *create(void *r, uint32_t f, int a, int w, int h) { (void)r; (void)f; (void)a; (void)w; (void)h; return (void *)(intptr_t)(0x100 + 0x10 * creates++); }
static void destroy(void *t) { (void)t; destroys++; }
static bool noop_mode(void *t, int m) { (void)t; (void)m; return true; }
static bool noop_blend(void *t, uint32_t m) { (void)t; (void)m; return true; }
static bool alpha_mod(void *t, uint8_t a) { (void)t; alpha_calls++; last_alpha = a; return true; }
int main(void) {
    setenv("PORT_TITLE", "Demo", 1);
    sdl.GetTicksNS = clock_ns; sdl.SetWindowTitle = set_title; sdl.PollEvent = poll; sdl.GetKeyboardState = keys;
    sdl.RenderClear = clear; sdl.RenderTexture = draw; sdl.RenderPresent = present; sdl.UpdateTexture = update;
    sdl.CreateTexture = create; sdl.DestroyTexture = destroy; sdl.SetTextureScaleMode = noop_mode;
    sdl.SetTextureBlendMode = noop_blend; sdl.SetTextureAlphaMod = alpha_mod;
    renderer = (void *)1;
    uint8_t rgb[3] = {0};
    /* off (the default): one texture, nothing shown between retraces */
    ticks = 1000000000ULL; port_sdl_frame(rgb, 1, 1); port_sdl_pump();
    assert(creates == 1 && presents == 1);
    ticks += 17000000ULL; port_sdl_tick();
    assert(presents == 1 && prev_texture == NULL);
    /* on: a second texture holds the older frame, and a tick between retraces shows the pair blended */
    port_settings[ps_find("fps60") - port_settings].value = 1;
    ticks = 2000000000ULL; port_sdl_frame(rgb, 1, 1); port_sdl_pump();      /* the frame before */
    ticks = 2020000000ULL; port_sdl_frame(rgb, 1, 1); port_sdl_pump();      /* the newest, 20 ms (a PAL retrace) later */
    assert(prev_texture != NULL && prev_texture != texture && creates == 2);
    int shown = presents;
    ticks += 10000000ULL; port_sdl_tick();                                  /* 10 ms: no picture is due yet */
    assert(presents == shown);
    ticks = 2020000000ULL + 16700000ULL; norder = 0; alpha_calls = 0; draws = 0;
    port_sdl_tick();                                                        /* 16.7 ms: due, five sixths of the way on */
    assert(presents == shown + 1 && draws == 2 && order[0] == (int)(intptr_t)prev_texture && order[1] == (int)(intptr_t)texture);
    assert(last_alpha >= 205 && last_alpha <= 215);
    /* a frame the game made, then a tick right at it: the older frame shows through unblended, and the pair rotate */
    void *newest = texture;
    ticks = 2040000000ULL; port_sdl_frame(rgb, 1, 1); port_sdl_pump();
    assert(prev_texture == newest && creates == 2);                         /* the older of the two was reused */
    /* turning it off again drops the second texture and ticks stop */
    port_settings[ps_find("fps60") - port_settings].value = 0;
    ticks = 2060000000ULL; port_sdl_frame(rgb, 1, 1); port_sdl_pump();
    assert(prev_texture == NULL && destroys == 1);
    shown = presents; ticks += 30000000ULL; port_sdl_tick();
    assert(presents == shown);
    return 0;
}
'''


def _compile_and_run(tmp_path, source, *args, name="t"):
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


def test_the_window_weights_frames_by_time_the_same_way_the_page_does(tmp_path):
    _compile_and_run(tmp_path, C_PRESENT % (KIT / "window" / "present.h"), name="present")


def test_the_projects_options_are_what_the_windows_rows_start_as_and_the_players_file_wins(tmp_path):
    _compile_and_run(tmp_path, C_SETTINGS % (KIT / "window" / "settings.h"), tmp_path / "options.ini",
                     tmp_path / "settings.ini", name="settings")


@pytest.mark.skipif(sys.platform == "win32", reason="the window code is SDL3 on macOS and Linux")
def test_the_window_blends_the_last_two_frames_between_retraces_only_when_60_fps_is_on(tmp_path):
    _compile_and_run(tmp_path, C_WINDOW % (KIT / "window" / "sdl.c"), name="window")


def test_the_host_shows_pictures_between_retraces_without_moving_the_retrace():
    """The retrace's deadline is fixed before the wait starts: the tick only fills time that was being slept, and a build
    without a window (the Miyoo's, Android's, the browser's) has none (a weak empty one in host.c)."""
    host = (KIT / "host.c").read_text()
    assert "__attribute__((weak)) void port_live_tick(void) {}" in host
    wait = host[host.index("static void wait_retrace(void)"):]
    wait = wait[:wait.index("static uint8_t *read_file")]
    assert wait.index("uint64_t deadline = monotonic_us()") < wait.index("port_live_tick();")
    assert "deadline" not in wait[wait.index("port_live_tick();"):wait.index("port_live_tick();") + 80]
