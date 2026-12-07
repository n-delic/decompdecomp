"""Compile one PC unit and normalize its symbol names, without a shell parsing Windows paths or compiler flags.

With --no-rename a file is only compiled: a harness build's (tools/ltcg.py), whose driver and stand-ins name the
unit's functions as the sources do, and which tools/dll2coff.py finds by those names in the link's map."""

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

COMPILE_SECONDS = 300
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
# what wine is told: no debug output in the compiler's log, and no offer to install Mono or Gecko should it make the
# prefix (decompdecomp makes it when Visual C++ 2017 is installed: its wine.py)
WINE_QUIET = {"WINEDEBUG": "-all", "WINEDLLOVERRIDES": "mscoree,mshtml="}
# how long the wine server stays after its last compile: then it leaves by itself, however the app ended (quit, Ctrl-C,
# killed); the next compile starts one again. Only here: this file is copied into each project and runs without
# decompdecomp (standard library only), so it can't share a constant with the app's wine.py
SERVER_IDLE_SECONDS = 600


def windows_path(path: str) -> str:
    """A path as a Windows program under wine reads it: /home/me/x.h is Z:\\home\\me\\x.h (wine's Z: is /), and
    a relative one keeps its place with backslashes. cl.exe reads /home/... as a switch."""
    return ("Z:" if path.startswith("/") else "") + path.replace("/", "\\")


def keep_wine_server(wine: str, env: dict) -> None:
    """A wine server that stays between compiles (`wineserver -p<seconds>`): wine started afresh for every file takes
    seconds. One already running stays, and the new one leaves at once. It's given no pipe of the build's: a server
    holding one would keep the build waiting for its output to end."""
    beside = [folder / "wineserver" for folder in (Path(wine).parent, Path(wine).resolve().parent)]
    server = next((str(s) for s in beside if s.is_file()), None) or shutil.which("wineserver")
    if server is None:
        return  # (wine starts one of its own, which only lives a few seconds)
    try:
        subprocess.run([server, f"-p{SERVER_IDLE_SECONDS}"], env=env, stdin=subprocess.DEVNULL,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        pass


def wine_setup() -> tuple[str, dict]:
    """The wine to run and its environment, found when the file builds (so a project configured before Visual C++
    2017 or wine was installed builds a 2017 file as soon as they are): $DECOMPNET_WINE, else wine on the PATH, in
    the prefix $DECOMPNET_WINE_PREFIX names, decompdecomp's own (it sets both for its builds). Never ~/.wine."""
    wine = os.environ.get("DECOMPNET_WINE") or shutil.which("wine")
    if not wine:
        sys.exit("compile.py: Visual C++ 2015 and newer, and the linker of link-time code generation (/GL, /LTCG), run "
                 "through wine on Linux and macOS, and this computer has no "
                 "wine: decompdecomp's Compilers & tools says how to get it")
    prefix = os.environ.get("DECOMPNET_WINE_PREFIX")
    if not prefix:
        sys.exit("compile.py: DECOMPNET_WINE_PREFIX names no wine prefix: decompdecomp sets it for its builds; by "
                 "hand, point it at a folder of its own (never your ~/.wine)")
    return wine, {**os.environ, **WINE_QUIET, "WINEPREFIX": prefix}


_MSPDB = ("mspdb80.dll", "mspdb100.dll", "mspdb110.dll", "mspdb120.dll", "mspdbcore.dll")  # (not mspdbsrv.exe: the server cl spawns, not a DLL it loads)


def _has_mspdb(folder: Path) -> bool:
    return any((folder / name).exists() for name in _MSPDB)


def _dll_dirs(compiler: str) -> list[str]:
    """DLL directories a cross-hosted cl.exe needs where its DLLs are looked for (_with_dll_dirs). A 2005-2013
    x86_amd64 compiler's mspdb*.dll sits in its parent `bin`, not beside it; a 2017 Hostx86/x64 compiler's sit in the
    sibling Hostx86/x86; and some tools are in Common7/IDE. Without these the x64 cross can't load mspdb*.dll. Empty
    when they're already beside cl.exe (2015+ native x64 and ordinary compiles), so those are unchanged."""
    cl = Path(compiler)
    if _has_mspdb(cl.parent):
        return []
    dirs: list[str] = []
    candidates: list[Path] = []
    candidates.extend(cl.parents)  # the `bin` root and up: the 32-bit mspdb for an x86_amd64 cross lives here
    grandparent = cl.parent.parent
    if grandparent.is_dir():
        try:
            candidates.extend(sorted(x for x in grandparent.iterdir() if x.is_dir()))  # siblings, e.g. 2017 Hostx86/x86
        except OSError:
            pass
    seen: set[str] = set()
    for folder in candidates:
        key = str(folder)
        if key not in seen:
            seen.add(key)
            if _has_mspdb(folder):
                dirs.append(key)
                break
    for up in cl.parents:
        ide = up / "Common7" / "IDE"
        if ide.is_dir():
            dirs.append(str(ide))
            break
    return dirs


def _winepath_from_dirs(dirs: list[str], existing: str = "") -> str:
    """The WINEPATH a cross-hosted cl.exe needs so wibo and wine find its mspdb*.dll: `dirs` in Windows form (Z:\\),
    joined with Windows' ';', then any existing WINEPATH. wibo and wine search here for a program's DLLs, not the
    unix PATH."""
    return ";".join(p for p in [*(windows_path(d) for d in dirs), existing] if p)


def _with_dll_dirs(env: dict, dirs: list[str], platform: str = sys.platform) -> dict:
    """`env` with _dll_dirs' folders where a cross-hosted cl.exe's DLLs are looked for: on Windows, where cl.exe runs
    by itself (configure.py's runner), the front of PATH; under wibo or wine, WINEPATH, which Windows ignores."""
    if platform == "win32":
        return {**env, "PATH": ";".join(p for p in [*dirs, env.get("PATH", "")] if p)}
    return {**env, "WINEPATH": _winepath_from_dirs(dirs, env.get("WINEPATH", ""))}


def compile_file(compiler: str, includes: list[str], output: str, source: str, flags: list[str], wrapper: str = "",
                 wine: bool = False) -> int:
    """cl.exe on `source`, through `wrapper` (wibo) or `wine`, with the compiler's DLL folders where its DLLs are
    looked for and every path in the form that runner reads: `flags` are its own switches, headers are searched in
    the project's include/ and in `includes`. Its exit code. A harness build's files compile through here too
    (tools/ltcg.py), as a plain unit's file does: the runner the file's version gets, and the folders its compiler
    needs."""
    Path(output).parent.mkdir(parents=True, exist_ok=True)
    env, path, runner = None, str, ""
    if wine:
        runner, env = wine_setup()
        keep_wine_server(runner, env)
        path = windows_path
    command = ([runner] if runner else [wrapper] if wrapper else []) + [
        compiler, *flags, f"/I{path('include')}", *(f"/I{path(d)}" for d in includes), f"/Fo{path(output)}",
        path(source)]
    extra = _dll_dirs(compiler)
    if extra:
        env = _with_dll_dirs(env if env is not None else dict(os.environ), extra)
    if not wine:
        return subprocess.run(command, env=env, timeout=COMPILE_SECONDS, creationflags=NO_WINDOW).returncode
    # wine's output to a file, then ours: the services the first wine program after a new server starts
    # (services.exe, winedevice.exe, rpcss.exe...) keep what it was given for as long as the server runs, and
    # given the build's pipe, they kept the build waiting for its end
    with tempfile.TemporaryFile() as said:
        try:
            result = subprocess.run(command, env=env, stdin=subprocess.DEVNULL, stdout=said, stderr=said,
                                    timeout=COMPILE_SECONDS, creationflags=NO_WINDOW)
        finally:
            said.seek(0)
            text = said.read().decode("utf-8", "replace")
            for name in (source, *includes, output):  # (its messages name them as given to it)
                text = text.replace(windows_path(name), name)
            sys.stdout.write(text)
            sys.stdout.flush()
    return result.returncode


def main() -> int:
    """Keep the compiler's arguments intact, and never rename symbols after a failed compile."""
    parser = argparse.ArgumentParser()
    parser.add_argument("--compiler", required=True)
    parser.add_argument("--include", required=True, action="append")  # each searched in turn: Visual C++'s, an SDK's
    parser.add_argument("--config", required=True)
    parser.add_argument("--wrapper", default="")  # wibo
    parser.add_argument("--wine", action="store_true")  # through wine: Visual C++ 2015+ (configure.py's WINE_FROM)
    parser.add_argument("--output", required=True)
    parser.add_argument("--source", required=True)
    # a file of a harness build (tools/ltcg.py's ltcg_cc rule): compiled, not renamed
    parser.add_argument("--no-rename", action="store_true")
    parser.add_argument("flags", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    flags = args.flags[1:] if args.flags[:1] == ["--"] else args.flags
    if code := compile_file(args.compiler, args.include, args.output, args.source, flags, args.wrapper, args.wine):
        return code
    if args.no_rename:
        return 0
    return subprocess.run([sys.executable, str(Path(__file__).with_name("names.py")), args.config, args.output],
                          timeout=COMPILE_SECONDS, creationflags=NO_WINDOW).returncode


if __name__ == "__main__":
    sys.exit(main())
