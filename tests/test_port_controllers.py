"""Port options: controllers and the Rumble Pak (port/wasm/options.py, consoles/n64/port_wasm/window/pads.h,
web/pads.js, and the host's controller calls in host.c)."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from decompnet.port.wasm import options

sys.path.insert(0, str(Path(__file__).parent))
from test_n64_port_host import HOST, _function  # noqa: E402

KIT = Path(__file__).resolve().parent.parent / "src" / "decompnet" / "consoles" / "n64" / "port_wasm"
PADS = ("pad_a", "pad_b", "pad_z", "pad_l", "pad_r", "pad_start")


def test_the_controller_rows_start_as_the_ports_own_layout_and_refuse_a_button_that_does_not_exist():
    record = options.normalize(None)
    assert record["players"] == "4" and record["rumble"] == "ON" and all(record[k] == "DEFAULT" for k in PADS)
    assert options.normalize({"pad_a": "NORTH", "players": "2"})["pad_a"] == "NORTH"
    with pytest.raises(Exception, match="Button A"):
        options.normalize({"pad_a": "TURBO"})
    with pytest.raises(Exception, match="Controllers"):
        options.normalize({"players": "5"})
    chosen = {"players": "2", "rumble": "OFF", "pad_z": "RSHOULDER"}
    ini = dict(line.split("=") for line in options.for_window(chosen).split())
    assert ini["players"] == "2" and ini["rumble"] == "OFF" and ini["pad_z"] == "RSHOULDER" and ini["pad_a"] == "DEFAULT"
    assert options.for_web(chosen)["rumble"] == "OFF"
    # the card says where each reaches: every build that has a gamepad
    rows = {row["key"]: row for row in options.card()}
    assert set(rows["rumble"]["applies"]) == {"web", "ios", "window", "steamdeck", "retroid"}


C_PADS = r'''
#include "%s"
#include <assert.h>
int main(void) {
    int own[PT_TARGETS] = {0, 0, 0, 0, 0, 0};
    /* the port's own layout: A on the bottom button, B on the other three, Z on either trigger */
    assert(pd_map(1u << PD_SOUTH, own) == 0x8000);
    assert(pd_map(1u << PD_WEST, own) == 0x4000 && pd_map(1u << PD_NORTH, own) == 0x4000);
    assert(pd_map(1u << PD_RTRIGGER, own) == 0x2000 && pd_map(1u << PD_LTRIGGER, own) == 0x2000);
    assert(pd_map(1u << PD_LSHOULDER, own) == 0x0020 && pd_map(1u << PD_RSHOULDER, own) == 0x0010);
    assert(pd_map(1u << PD_START, own) == 0x1000 && pd_map(0, own) == 0);
    /* a chosen button is the only one: Z moved to the right shoulder (value 6 is source 5), A to the top button */
    int moved[PT_TARGETS] = {PD_NORTH + 1, 0, PD_RSHOULDER + 1, 0, 0, 0};
    assert(pd_map(1u << PD_RSHOULDER, moved) == (0x2000 | 0x0010)); /* Z, and R still has its own */
    assert(pd_map(1u << PD_RTRIGGER, moved) == 0);            /* the trigger isn't Z now */
    assert(pd_map(1u << PD_NORTH, moved) == (0x8000 | 0x4000)); /* A on it, and B still has its own */
    assert(pd_map(1u << PD_SOUTH, moved) == 0);
    /* ports: the first free one below the player count */
    int taken[4] = {1, 0, 0, 0};
    assert(pd_slot(taken, 4) == 1 && pd_slot(taken, 1) == -1);
    taken[1] = taken[2] = taken[3] = 1;
    assert(pd_slot(taken, 4) == -1);
    taken[0] = 0;
    assert(pd_slot(taken, 4) == 0);
    printf("ok\n");
    return 0;
}
'''


@pytest.mark.skipif(shutil.which("cc") is None, reason="needs a C compiler")
def test_the_window_maps_gamepad_buttons_and_gives_each_gamepad_the_first_free_port(tmp_path):
    main = tmp_path / "main.c"
    main.write_text('#include <stdio.h>\n' + C_PADS % (KIT / "window" / "pads.h"))
    program = tmp_path / "pads"
    done = subprocess.run(["cc", "-Wall", "-Wextra", "-Werror", "-o", str(program), str(main)], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    assert subprocess.run([str(program)], capture_output=True, text=True, timeout=30).stdout == "ok\n"


C_HOST = r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
typedef uint32_t u32;
struct w2c_env;
#define PFS_MOTOR_INITIALIZED 8u
static uint8_t memory[4096];
static uint8_t *M = memory;
uint32_t port_tlb_canon(uint32_t a) { return a; }
static inline uint32_t gv(uint32_t a) { return a >= 0xC0000000u ? port_tlb_canon(a) : a; }
static int plugged[4] = {1, 0, 0, 0}, shakes[4], motor[4], log_n;
static int can_shake[4];
int port_live_pad(int i, uint16_t *b, int8_t *x, int8_t *y) { *b = 0x8000; *x = 5; *y = -5; return plugged[i]; }
int port_live_rumble_ok(int ch) { return can_shake[ch]; }
void port_live_rumble(int ch, int on) { motor[ch] = on; shakes[ch]++; log_n++; }
%s
int main(void) {
    u32 bits = 0x100, status = 0x200, pfs = 0x300;
    /* nothing but the first controller, as always: no pak, the others report no response */
    w2c_env_osContInit(NULL, 0, bits, status);
    assert(M[bits] == 1 && M[status + 2] == 0 && M[status + 3] == 0 && M[status + 4 + 3] == 8);
    assert(w2c_env_osMotorInit(NULL, 0, pfs, 0) == 1);           /* PFS_ERR_NOPACK */
    assert(w2c_env_osPfsInit(NULL, 0, pfs, 0) == 1);
    /* a second gamepad that can shake, and the first one too */
    plugged[1] = 1; can_shake[0] = can_shake[1] = 1;
    w2c_env_osContInit(NULL, 0, bits, status);
    assert(M[bits] == 3);
    assert(M[status + 2] == 1 && M[status + 4 + 2] == 1 && M[status + 8 + 3] == 8);   /* a pak in each, none for port 3 */
    u32 found = 0x400;
    w2c_env_osPfsIsPlug(NULL, 0, found);
    assert(M[found] == 3);
    assert(w2c_env_osPfsInit(NULL, 0, pfs, 1) == 11);            /* a Rumble Pak is not a Controller Pak */
    /* the game's own detection: osMotorInit fills its OSPfs, osMotorAccess then drives that port's motor */
    assert(w2c_env_0x5F_osMotorAccess(NULL, pfs, 1) == 5);       /* not initialised */
    assert(w2c_env_osMotorInit(NULL, 0x500, pfs, 1) == 0);
    assert(M[pfs + 3] == 8 && M[pfs + 11] == 1 && M[pfs + 7] == 0 && M[pfs + 6] == 5);
    assert(w2c_env_0x5F_osMotorAccess(NULL, pfs, 1) == 0 && motor[1] == 1 && motor[0] == 0);
    assert(w2c_env_0x5F_osMotorAccess(NULL, pfs, 0) == 0 && motor[1] == 0);
    /* a gamepad that cannot shake has no pak, and the choice off (the host hook says so) takes it away */
    can_shake[1] = 0;
    assert(w2c_env_osMotorInit(NULL, 0, pfs, 1) == 1);
    /* the pad's data: the second port answers with its own gamepad, the third with no response */
    printf("ok\n");
    return 0;
}
'''


@pytest.mark.skipif(shutil.which("cc") is None, reason="needs a C compiler")
def test_the_host_reports_a_controller_per_gamepad_and_a_rumble_pak_through_the_games_own_detection(tmp_path):
    text = HOST.read_text()
    functions = "\n".join(_function(text, name) for name in (
        "be32", "wbe32", "wbe16", "pad_plugged", "pad_pak", "controller_status", "w2c_env_osContInit", "w2c_env_osMotorInit",
        "w2c_env_0x5F_osMotorAccess", "w2c_env_osPfsIsPlug", "w2c_env_osPfsInit"))
    source = tmp_path / "t.c"
    source.write_text(C_HOST % functions)
    program = tmp_path / "t"
    done = subprocess.run(["cc", "-Wall", "-Wno-unused-function", "-o", str(program), str(source)], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    ran = subprocess.run([str(program)], capture_output=True, text=True, timeout=30)
    assert ran.returncode == 0 and ran.stdout == "ok\n", ran.stderr


def test_the_hosts_with_one_controller_see_what_they_always_saw():
    """The Check tools, lockstep runs and the other hosts define no controller hooks: the weak defaults say no pad and no pak,
    and nothing in the Check tools reads the options or the pad files."""
    text = HOST.read_text()
    assert "__attribute__((weak)) int port_live_pad" in text and "__attribute__((weak)) int port_live_rumble_ok" in text
    for name in ("android/android.c", "miyoo/miyoo.c"):
        assert "port_live_pad" not in (KIT / name).read_text()  # (they keep the weak defaults)
    for tool in sorted((HOST.parents[4] / "port").rglob("check*.py")):
        assert "pad_a" not in tool.read_text() and "port_live_rumble" not in tool.read_text()


NODE = shutil.which("node")


def _node(script: str):
    done = subprocess.run([NODE, "--input-type=module", "-e", f'import * as p from "{(KIT / "web" / "pads.js").as_uri()}";\n{script}'],
                          capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


@pytest.mark.skipif(NODE is None, reason="needs node")
def test_the_browser_maps_buttons_like_the_window_and_gives_each_gamepad_a_port_that_it_keeps():
    out = _node("""
const pad = (down = [], axes = [0, 0, 0, 0], extra = {}) => ({ connected: true, axes,
  buttons: Array.from({ length: 17 }, (_, i) => ({ pressed: down.includes(i), value: down.includes(i) ? 1 : 0 })), ...extra });
const log = {};
log.own = [p.readPad(pad([0])).buttons, p.readPad(pad([3])).buttons, p.readPad(pad([7])).buttons, p.readPad(pad([9])).buttons];
log.moved = [p.readPad(pad([5]), { pad_z: "RSHOULDER" }).buttons, p.readPad(pad([7]), { pad_z: "RSHOULDER" }).buttons,
  p.readPad(pad([0]), { pad_a: "NORTH" }).buttons, p.readPad(pad([3]), { pad_a: "NORTH" }).buttons];
const stick = p.readPad(pad([12], [0.5, -0.5, 0, 0.9]));
log.stick = [stick.buttons, stick.x, stick.y, stick.used];
log.idle = p.readPad(pad());
log.packed = p.pack({ buttons: 0x8000, x: 80, y: -80 });
const assign = p.portAssigner();
const a = pad(), b = pad(), c = pad();
log.ports = [assign([a], 4), assign([a, b], 4), assign([a, null, c], 4), assign([a, b, c], 4), assign([a, b, c], 2)];
log.players1 = p.portAssigner()([a, b], 1);
console.log(JSON.stringify(log));
""")
    assert out["own"] == [0x8000, 0x4000, 0x2000, 0x1000]
    assert out["moved"] == [0x2000 | 0x0010, 0, 0, 0x8000 | 0x4000]
    assert out["stick"] == [0x0800 | 0x0004, 40, 40, True]
    assert out["idle"]["used"] is False and out["packed"] == (0x8000 << 16 | 80 << 8 | 0xB0)
    # first gamepad: port 0; the next ones the next free ports; a port stays with its gamepad when another leaves (the one that arrives next takes the free port)
    assert out["ports"] == [[0, None, None, None], [0, 1, None, None], [0, 2, None, None], [0, 2, 1, None], [0, 2, None, None]]
    assert out["players1"] == [0, None, None, None]


@pytest.mark.skipif(NODE is None, reason="needs node")
def test_the_rumble_pak_shakes_the_gamepad_until_the_game_turns_it_off():
    out = _node("""
const calls = [], timers = [];
const gp = { vibrationActuator: { playEffect: (kind, o) => { calls.push(["play", kind, o.duration]); return Promise.resolve(); },
  reset: () => { calls.push(["reset"]); return Promise.resolve(); } } };
const r = p.rumbler({ setInterval: (f) => { timers.push(f); return timers.length; }, clearInterval: (id) => calls.push(["clear", id]) });
const log = {};
log.can = [r.can(gp), r.can({}), r.can(null)];
r.set(0, gp, true);
timers[0]();                                  // the browser stops an effect after its duration, so it is renewed
await Promise.resolve();
r.set(0, gp, false);
r.set(1, null, true);                         // no gamepad on the port: nothing happens
log.calls = calls;
console.log(JSON.stringify(log));
""")
    assert out["can"] == [True, False, False]
    assert out["calls"] == [["play", "dual-rumble", 1500], ["play", "dual-rumble", 1500], ["clear", 1], ["reset"]]


def test_the_browser_imports_the_hosts_controller_calls_and_defaults_to_one_controller():
    live = (KIT / "web" / "live.c").read_text()
    runtime = (HOST.parents[3] / "port" / "wasm" / "web" / "runtime.js").read_text()
    imports = re.findall(r'IMPORT\("(pad_\w+)"\)', live)
    assert set(imports) == {"pad_plugged", "pad_input", "pad_pak", "pad_rumble"}
    for name in imports:
        assert f"{name}:" in runtime
    # the runtime answers "no" when a page gives it no gamepads, so a page without them still starts
    assert runtime.count("...padImports(io)") == 2 and "io.padPlugged?.(port)" in runtime


C_WINDOW = r'''
#include "%s"
#include <assert.h>
#include <stdint.h>
static unsigned held_by[8];                 /* per fake gamepad: the buttons held, as bits of G_* */
static int rumbled[4][3], rumble_calls;
static const uint8_t keys[512];
static const uint8_t *keyboard(int *n) { (void)n; return keys; }
static void *open_pad(uint32_t which) { return (void *)(uintptr_t)(0x100 + which); }
static uint32_t pad_id(void *g) { return (uint32_t)((uintptr_t)g - 0x100); }
static bool pad_button(void *g, int b) { return held_by[pad_id(g)] >> b & 1; }
static int16_t pad_axis(void *g, int a) { (void)g; (void)a; return 0; }
static void close_pad(void *g) { (void)g; }
static bool rumble(void *g, uint16_t low, uint16_t high, uint32_t ms) {
    int port = (int)pad_id(g) - 1;           /* the fake ids are 1 to 4 */
    rumbled[port][0] = low; rumbled[port][1] = high; rumbled[port][2] = (int)ms; rumble_calls++;
    return true;
}
static void set(const char *key, int value) { port_settings[ps_find(key) - port_settings].value = value; }
int main(void) {
    sdl.GetKeyboardState = keyboard; sdl.OpenGamepad = open_pad; sdl.GetGamepadID = pad_id;
    sdl.GetGamepadButton = pad_button; sdl.GetGamepadAxis = pad_axis; sdl.CloseGamepad = close_pad; sdl.RumbleGamepad = rumble;
    uint16_t b; int8_t x, y;
    set("players", 2);                                          /* the row's value 2 is "3": up to 3 players */
    assert(!port_sdl_pad(1, &b, &x, &y) && port_sdl_pad(0, &b, &x, &y) == 0);  /* nothing plugged: only the keyboard's port */
    pad_added(1); pad_added(2); pad_added(3); pad_added(4);     /* the first three take ports 0 to 2, the fourth has none */
    assert(pads[0] && pads[1] && pads[2] && !pads[3]);
    held_by[1] = 1u << G_SOUTH;                                 /* the first gamepad presses A: that is port 0's */
    held_by[2] = 1u << G_EAST | 1u << G_UP;                      /* the second: B and up, port 1's, not port 0's */
    read_controls();
    assert(port_sdl_input(&b, &x, &y) && b == 0x8000);
    assert(port_sdl_pad(1, &b, &x, &y) == 1 && b == (0x4000 | 0x0800));
    assert(port_sdl_pad(2, &b, &x, &y) == 1 && b == 0);
    assert(port_sdl_pad(3, &b, &x, &y) == 0);
    /* a remapped button: Z on the left face button, which B also uses by default */
    set("pad_z", 3);                                            /* DEFAULT, then SOUTH EAST WEST NORTH: 3 is WEST */
    held_by[3] = 1u << G_WEST;                                  /* the third gamepad, port 2 */
    read_controls();
    assert(port_sdl_pad(2, &b, &x, &y) == 1 && b == (0x2000 | 0x4000));  /* WEST is Z now, and B keeps it too */
    /* the menu open: the game gets none */
    port_menu.open = 1; read_controls(); port_menu.open = 0;
    assert(port_sdl_pad(1, &b, &x, &y) == 1 && b == 0);
    /* a Rumble Pak in each port that has a gamepad, while the choice is on */
    read_controls();
    assert(port_sdl_rumble_ok(0) && port_sdl_rumble_ok(1) && !port_sdl_rumble_ok(3));
    port_sdl_rumble(1, 1);
    assert(rumble_calls == 1 && rumbled[1][0] > 0 && rumbled[1][2] > 1000);
    port_sdl_rumble(1, 0);
    assert(rumbled[1][0] == 0 && rumbled[1][2] == 0);
    set("rumble", 0); read_controls();
    assert(!port_sdl_rumble_ok(0) && !port_sdl_rumble_ok(1));    /* the choice off: the game finds none */
    /* unplugging frees the port; the next gamepad takes it */
    pad_removed(1);
    assert(!pads[0] && pads[1]);
    pad_added(4);
    assert(pads[0] == open_pad(4));
    return 0;
}
'''


def test_the_window_gives_each_gamepad_a_port_maps_its_buttons_and_shakes_it_for_the_rumble_pak(tmp_path):
    from test_port_graphics import _run
    _run(tmp_path, C_WINDOW % (KIT / "window" / "sdl.c"), "pads")
