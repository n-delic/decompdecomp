"""The Retroid Pocket build of a finished game (docs/PORTING.md, "Export"): the native build (build.py) compiled for
64-bit ARM Linux and packed as a port for ROCKNIX, the Linux the Retroid Pocket 5, Mini and Flip 2 run from an SD card
(and other 64-bit ARM handhelds with ROCKNIX, JELOS or another PortMaster system). It runs the user's own ROM, which
the folder holds, never the export.

What it reuses: everything build.py makes up to the game's C (wasm2c's output, its function table and stubs), so a
Retroid export after a Play rebuilds nothing of the game. Only the host is compiled again, with the pinned Zig for
aarch64 Linux and glibc 2.28, for the baseline ARMv8-A every 64-bit Retroid model has: the PC's native host with its
window of its own (window/sdl.c, PORT_WINDOW) full screen (PORT_FULLSCREEN), the device's buttons a gamepad.

SDL3 isn't in the pack: SDL is opened at run time, from the system (ROCKNIX ships it) or a copy in the folder's lib/.
The pack (`package`) is ports/: <Folder>.sh (what the Ports menu starts) beside <folder>/ with the program, the
project's ROM as rom.z64 (the user's own copy, for their own device; the export folder is never committed) and a
README. Stock Android, which Retroids ship with, has its own export: android.py (an APK).
"""

from __future__ import annotations

import re
import shutil
import stat
from pathlib import Path

from ... import consoles, toolchains
from ...network import NetworkError
from . import build as native

TARGET = ["-target", "aarch64-linux-gnu.2.28"]
FLAGS = ["-O2", "-g0", "-fno-strict-aliasing", "-fwrapv", "-fno-delete-null-pointer-checks", "-Wno-everything"]
STEPS = (*native.STEPS, "Building for the Retroid Pocket")


def _folder(title: str) -> str:
    """A folder name from the game's title: letters and digits, as the Ports menu lists it."""
    return re.sub(r"[^A-Za-z0-9]+", "", title.title())[:32] or "Game"


def build(repo: Path, *, console: str = "n64", log=print, steps=STEPS, leave_out=(), library_c=None,
          library_names=None, function_headers=None, recomp=None, runtime_image=None, code_offsets=None,
          idle_random=None) -> Path:
    """Build the game for the PC (only what changed), then its host for 64-bit ARM Linux: port/wasm/build/retroid/
    game. `recomp`: the console's recompiler's output (play.recompiled), as in the native build (recomp.py)."""
    native.build(repo, console=console, log=log, steps=steps, leave_out=leave_out, library_c=library_c,
                 library_names=library_names, function_headers=function_headers, recomp=recomp, runtime_image=runtime_image,
                 code_offsets=code_offsets, idle_random=idle_random)
    repo = Path(repo).expanduser().resolve()
    host = Path(consoles.get(console).port_kit.wasm)
    if not (host / "window" / "sdl.c").is_file():
        raise NetworkError(f"{consoles.get(console).name} has no host with a window of its own yet")
    native.Progress(log, steps).start(STEPS[-1])
    log("building the game for the Retroid Pocket (64-bit ARM Linux)")
    wabt = toolchains.ensure("wabt", log=log)
    out = repo / "port" / "wasm" / "build"
    rt = wabt / "share" / "wabt" / "wasm2c"
    # the native build's own units (build.py, "building the host"): a 64-bit chip reserves wasm2c's memory itself
    units = [*sorted((out / "c").glob("game_*.c")), rt / "wasm-rt-impl.c", rt / "wasm-rt-mem-impl.c",
             rt / "wasm-rt-exceptions-impl.c", *sorted(host.glob("*.c")), *native.game_host(host, repo),
             *sorted(host.glob("window/*.c")), out / "funcs.c", out / "stubs.c", out / "interp.c"]
    return native.cross_host(repo, "retroid", "the Retroid Pocket", units, TARGET, FLAGS,
                             ["-lpthread", "-ldl", "-lm"], recomp, log)


LAUNCH = r"""#!/bin/bash
# {title} on the Retroid Pocket (ROCKNIX or another PortMaster system), from your own ROM. Start it from the Ports
# menu. What the game writes stays in {folder}/: its saves in game.eep, its log in play.log. Made by decompdecomp's
# Retroid Pocket export.
DIR="$(cd "$(dirname "$0")" && pwd)/{folder}"
cd "$DIR" || exit 1
ROM=""
for f in rom.z64 *.z64 *.n64 *.v64; do
    [ -f "$f" ] && {{ ROM="$f"; break; }}
done
: > play.log
if [ -z "$ROM" ]; then
    echo "$(date) No ROM: put your copy of {title} in $DIR as rom.z64." >> play.log
    exit 1
fi
# SDL3, opened by the game as it starts: one in lib/ here, else the system's
if [ -z "$PORT_SDL" ]; then
    for SDL in "$DIR/lib/libSDL3.so.0" /usr/lib/libSDL3.so.0 /usr/lib64/libSDL3.so.0 \
               /usr/lib/aarch64-linux-gnu/libSDL3.so.0; do
        [ -f "$SDL" ] && {{ export PORT_SDL="$SDL"; break; }}
    done
fi
[ -n "$PORT_SDL" ] && export LD_LIBRARY_PATH="${{LD_LIBRARY_PATH:+$LD_LIBRARY_PATH:}}$(dirname "$PORT_SDL")"
chmod +x ./game 2>/dev/null
echo "$(date) $ROM, SDL3: ${{PORT_SDL:-none found}}" >> play.log
PORT_WINDOW=1 PORT_FULLSCREEN="${{PORT_FULLSCREEN:-1}}" PORT_TITLE="{title}" PORT_SAVE="$DIR/game.eep" \
    PORT_OPTIONS="$DIR/options.ini" PORT_SPLASH="$DIR/splash.bin" \
    ./game "$ROM" 0 >> play.log 2>&1
status=$?
[ $status = 5 ] && echo "$(date) {title} couldn't open its window (SDL3 wasn't found or didn't start)." >> play.log
exit $status
"""

README = """{title} for the Retroid Pocket
{underline}

The game, compiled for 64-bit ARM Linux from its decompilation, as a port for ROCKNIX (the Retroid Pocket 5, Mini
and Flip 2 boot it from an SD card) and other PortMaster systems. Nothing here is the game's ROM: you need your own
copy. On stock Android, export the APK instead (For Retroid Pocket / Android).

Install
-------

1. Copy everything in this folder's ports/ to the ports/ folder of your ROCKNIX games card (roms/ports/), so
   {folder}.sh and the {folder} folder sit side by side.
2. {rom_step}
3. Restart the frontend (or rescan games), then start {title} from Ports.

Buttons
-------

The device's gamepad: A is A, B, X and Y are B, the left stick and the d-pad steer, the right stick is the C
buttons, L1 is L, R1 is R, L2 and R2 are Z, START is START. The game's own saves are kept in {folder}/game.eep.

If it doesn't start, {folder}/play.log says why. It needs SDL3, which ROCKNIX carries; a copy of libSDL3.so.0 for
64-bit ARM in {folder}/lib/ is used first.
"""


def _write(path: Path, text: str, executable: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    if executable:
        path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def package(program: Path, dest: Path, title: str, rom: str = "", rom_file: Path | None = None,
            options: dict | None = None, splash: bytes | None = None) -> Path:
    """The port in `dest` (replaced): ports/<Folder>.sh and ports/<Folder>/ with the program, the project's ROM
    (`rom_file`) as rom.z64 when given, and a README. `rom` names its version for the README."""
    folder = _folder(title)
    if dest.exists():
        shutil.rmtree(dest)
    game = dest / "ports" / folder
    game.mkdir(parents=True)
    shutil.copy2(program, game / "game")
    (game / "game").chmod(0o755)
    if options is not None:  # the project's port options (options.py): the settings menu's defaults
        from . import options as opts
        _write(game / "options.ini", opts.for_window(options))
    if splash:  # the port option "splash screen" (splash.py), read by window/splash.h
        (game / "splash.bin").write_bytes(splash)
    safe = re.sub(r'[\\"$`]+', "", title).strip() or folder  # (inside the script's double quotes)
    _write(dest / "ports" / f"{folder}.sh", LAUNCH.format(title=safe, folder=folder), executable=True)
    if rom_file is not None:
        shutil.copyfile(rom_file, game / "rom.z64")
        step = (f"Your ROM is already in ports/{folder}/ as rom.z64 (copied from your project). It's your own copy: "
                "keep this folder to yourself.")
    else:
        step = (f"Put your ROM of {title} in ports/{folder}/ as rom.z64 ({rom or 'the version this export is for'}). "
                "A .v64 or .n64 dump works too.")
    heading = f"{title} for the Retroid Pocket"
    _write(dest / "README.txt", README.format(title=title, folder=folder, rom_step=step,
                                              underline="=" * len(heading)))
    return dest


def instructions(dest: Path, title: str) -> list[str]:
    """What the player does with the pack, one step a line."""
    folder = _folder(title)
    rom = ("Your ROM is already in " + folder + "/ as rom.z64." if (dest / "ports" / folder / "rom.z64").is_file()
           else f"Put your ROM of {title} in ports/{folder}/ as rom.z64.")
    return [f"Copy what's in {dest / 'ports'} to roms/ports/ on your Retroid Pocket's ROCKNIX card.",
            rom, f"Rescan games, then start {title} from Ports ({folder}.sh)."]
