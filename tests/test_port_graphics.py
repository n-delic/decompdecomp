"""Graphics port options (port/wasm/options.py): internal resolution, aspect ratio, texture filtering, vsync and the
window's start in full screen, chosen in the Porting tab, carried by each export and offered by each player's menu."""
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from decompnet.port.wasm import options

KIT = Path(__file__).resolve().parent.parent / "src" / "decompnet" / "consoles" / "n64" / "port_wasm"
GRAPHICS = ["scale", "aspect", "texfilter", "vsync", "fullscreen"]


def test_each_graphics_option_has_its_choices_a_default_and_says_where_it_reaches():
    rows = {row["key"]: row for row in options.card()}
    assert set(GRAPHICS) <= set(rows)
    assert rows["scale"]["values"] == ["1X", "2X", "3X", "4X"] and rows["scale"]["default"] == "2X"
    assert rows["aspect"]["default"] == "4:3" and rows["texfilter"]["default"] == "GAME"
    assert rows["vsync"]["default"] == "OFF" and rows["fullscreen"]["default"] == "OFF"
    for key in GRAPHICS:
        assert rows[key]["applies"] and rows[key]["hint"] and set(rows[key].get("names", {})) <= set(rows[key]["values"])
    # the browser has no vsync or start-in-full-screen choice (it syncs always, and goes full screen on a click)
    assert "web" not in rows["vsync"]["applies"] and "web" not in rows["fullscreen"]["applies"]
    assert "window" not in rows["scale"]["applies"] and "window" not in rows["texfilter"]["applies"]


def test_a_graphics_choice_that_is_not_a_choice_is_refused_and_the_files_carry_each():
    with pytest.raises(Exception, match="Aspect ratio"):
        options.normalize({"aspect": "21:9"})
    chosen = {"scale": "4X", "aspect": "16:9", "texfilter": "SMOOTH", "vsync": "ON", "fullscreen": "ON"}
    assert {k: options.for_web(chosen)[k] for k in chosen} == chosen
    ini = dict(line.split("=") for line in options.for_window(chosen).split())
    assert all(ini[k] == v for k, v in chosen.items())  # the window's file names the menu's own keys and choices


def test_every_option_row_the_menus_have_is_a_row_the_card_has_and_the_other_way_round():
    header = (KIT / "window" / "settings.h").read_text()
    script = (KIT / "web" / "settings.js").read_text()
    for row in options.menu_rows():  # (the splash is the project's alone: no row in a player's menu)
        key = row["key"]
        in_window = f'"{key}"' in header
        in_web = f'key: "{key}"' in script
        assert in_window or in_web, key
        if in_window:  # the same choices, word for word
            line = next(l for l in header.splitlines() if f'"{key}"' in l and "PS_CHOICE" in l)
            assert all(f'"{v}"' in line for v in row["values"]), key
        if in_web:
            line = next(l for l in script.splitlines() if f'key: "{key}"' in l)
            assert all(f'"{v}"' in line for v in row["values"]), key


C_VIEW = r'''
#include "%s"
#include <assert.h>
int main(void) {
    int w, h, mode;
    float x, y, mw, mh;
    vw_logical(VW_4_3, &w, &h, &mode);  assert(w == 640 && h == 480 && mode == VW_LETTERBOX);
    vw_logical(VW_16_9, &w, &h, &mode); assert(w == 854 && h == 480 && mode == VW_LETTERBOX);  /* 16:9 within a 480 line frame */
    vw_logical(VW_FILL, &w, &h, &mode); assert(w == 640 && h == 480 && mode == VW_STRETCH);
    vw_logical(99, &w, &h, &mode);      assert(w == 640 && mode == VW_LETTERBOX);               /* unknown: the console's */
    vw_menu(VW_4_3, &x, &y, &mw, &mh);  assert(x == 0 && y == 0 && mw == 640 && mh == 480);
    vw_menu(VW_16_9, &x, &y, &mw, &mh); assert(x == 107 && y == 0 && mw == 640 && mh == 480);  /* centred, not stretched */
    vw_menu(VW_FILL, &x, &y, &mw, &mh); assert(x == 0 && mw == 640);
    return 0;
}
'''

C_WINDOW = r'''
#include "%s"
#include <assert.h>
static int logical[3], logical_calls, vsync = -1;
static float menu_rect[4]; static int menu_drawn;
static bool set_logical(void *r, int w, int h, int mode) { (void)r; logical[0] = w; logical[1] = h; logical[2] = mode; logical_calls++; return true; }
static bool set_vsync(void *r, int v) { (void)r; vsync = v; return true; }
static bool clear(void *r) { (void)r; return true; }
static bool draw(void *r, void *t, const void *src, const void *dst) {
    (void)r; (void)src;
    if (t == overlay && dst) { memcpy(menu_rect, dst, sizeof menu_rect); menu_drawn++; }
    return true;
}
static bool update(void *t, const void *r, const void *p, int pitch) { (void)t; (void)r; (void)p; (void)pitch; return true; }
static uint64_t clock_ns(void) { return 0; }
static void *create(void *r, uint32_t f, int a, int w, int h) { (void)r; (void)f; (void)a; (void)w; (void)h; return (void *)0x10; }
static bool blend(void *t, uint32_t m) { (void)t; (void)m; return true; }
int main(void) {
    sdl.SetRenderLogicalPresentation = set_logical; sdl.SetRenderVSync = set_vsync; sdl.RenderClear = clear;
    sdl.RenderTexture = draw; sdl.UpdateTexture = update; sdl.GetTicksNS = clock_ns; sdl.CreateTexture = create;
    sdl.SetTextureBlendMode = blend;
    apply_view();                                     /* no renderer yet: nothing */
    assert(logical_calls == 0);
    renderer = (void *)1;
    apply_view();                                     /* the defaults: the console's 4:3, no vsync */
    assert(logical[0] == 640 && logical[2] == VW_LETTERBOX && vsync == 0);
    port_settings[ps_find("aspect") - port_settings].value = 1;
    port_settings[ps_find("vsync") - port_settings].value = 1;
    apply_view();
    assert(logical[0] == 854 && logical[1] == 480 && logical[2] == VW_LETTERBOX && vsync == 1);
    port_menu.open = 1;                               /* the menu's picture stays 4:3 in the wide frame */
    draw_picture(0, 0);
    assert(menu_drawn == 1 && menu_rect[0] == 107 && menu_rect[1] == 0 && menu_rect[2] == 640 && menu_rect[3] == 480);
    port_settings[ps_find("aspect") - port_settings].value = 2;
    apply_view();
    assert(logical[0] == 640 && logical[2] == VW_STRETCH);
    return 0;
}
'''


def _run(tmp_path, source, name):
    cc = shutil.which("cc") or shutil.which("clang")
    if not cc:
        pytest.skip("needs a C compiler")
    file = tmp_path / f"{name}.c"
    file.write_text(source)
    program = tmp_path / name
    done = subprocess.run([cc, "-Wall", "-Wextra", "-o", str(program), str(file), "-lpthread",
                           *([] if sys.platform == "darwin" else ["-ldl"])], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    done = subprocess.run([str(program)], capture_output=True, text=True)
    assert done.returncode == 0, done.stdout + done.stderr


def test_the_window_lays_out_each_aspect_choice(tmp_path):
    _run(tmp_path, C_VIEW % (KIT / "window" / "view.h"), "view")


@pytest.mark.skipif(sys.platform == "win32", reason="the window code is SDL3 on macOS and Linux")
def test_the_window_applies_aspect_and_vsync_and_keeps_the_menu_four_by_three(tmp_path):
    _run(tmp_path, C_WINDOW % (KIT / "window" / "sdl.c"), "window")


@pytest.mark.skipif(shutil.which("node") is None, reason="needs node")
def test_the_gpu_renderer_overrides_texture_filtering_only_where_asked_and_only_for_textured_draws():
    script = f'''
import {{ GpuRenderer }} from "{(KIT / "web" / "gl.js").as_uri()}";
const f = (mode, d) => GpuRenderer.prototype.filtered.call({{ texFilter: mode }}, d);
const set = (mode) => {{ const o = {{ texFilter: "GAME" }}; GpuRenderer.prototype.setTextureFilter.call(o, mode); return o.texFilter; }};
const bilerp = {{ kind: 0, flags: 16, modeH: 0x2000 | 0x800 | 0x70000 }}, point = {{ kind: 0, flags: 16 | 4, modeH: 0 }};
const copy = {{ kind: 1, flags: 16, modeH: 0 }}, plain = {{ kind: 0, flags: 0, modeH: 0 }};
const out = {{
  game: f("GAME", point) === point, none: f(undefined, point) === point,
  sharp: [(f("SHARP", bilerp).modeH >>> 12) & 3, f("SHARP", bilerp).modeH & 0x70000],
  smooth: [(f("SMOOTH", point).modeH >>> 12) & 3, (f("SMOOTH", point).modeH & 0x800) !== 0, f("SMOOTH", point).flags & 4],
  untouched: [f("SMOOTH", copy) === copy, f("SHARP", plain) === plain],
  set: [set("SHARP"), set("SMOOTH"), set("nonsense"), set(undefined)],
}};
console.log(JSON.stringify(out));'''
    done = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    out = json.loads(done.stdout)
    assert out["game"] and out["none"]                 # the game's own filtering is the default
    assert out["sharp"] == [0, 0x70000]                # nearest, the rest of the draw's modes untouched
    assert out["smooth"] == [2, True, 0]               # bilinear, point flag cleared
    assert out["untouched"] == [True, True]            # copy mode and untextured draws never filter
    assert out["set"] == ["SHARP", "SMOOTH", "GAME", "GAME"]


def test_the_page_applies_each_graphics_row_and_starts_from_the_projects_options():
    play = (KIT / "web" / "play.js").read_text()
    page = (KIT / "web" / "index.html").read_text()
    assert 'key === "aspect"' in play and '$("play").dataset.aspect = text' in play
    assert 'key === "texfilter"' in play and "gpu.setTextureFilter" in play and 'key === "scale"' in play
    assert "options.scale" in play and "...(options || {})" in play  # the project's choices are what an unset row starts as
    for aspect in ("16:9", "FILL"):
        assert f'#play[data-aspect="{aspect}"] canvas' in page
