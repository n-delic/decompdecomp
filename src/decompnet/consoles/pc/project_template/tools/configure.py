#!/usr/bin/env python3
"""Write build.ninja and objdiff.json for this PC (Windows) decompilation, then run `ninja`.

    python tools/configure.py VERSION [--msvc DIR ...] [--wibo PATH] [--own VERSION=RUNNER,CL,INCLUDE]

The build cuts every function out of your copy of the game (orig/, see config/VERSION/functions.json) into objects,
one per source file (tools/delink.py), and compiles src/ with the game's Visual C++ (run through wibo on Linux and
macOS, Visual C++ 2015 and newer through wine, which wibo can't run them on: the build finds wine and its prefix in
$DECOMPNET_WINE and $DECOMPNET_WINE_PREFIX, and the packs wine runs in $DECOMPNET_WINE_PACKS, which decompdecomp
sets): each file with its own version when config/VERSION/file_compilers.json names one, and with the more flags
config/VERSION/file_flags.json gives it (/Oy-: the frame pointer kept). objdiff.json (for objdiff and decompdecomp)
compares every source file's functions with the original's. `ninja rebuild` puts the whole program back together from
them (tools/rebuild.py) and checks it against your copy. A game built with link-time code generation (LTCG = True:
units with a driver in harness/) builds those units through tools/ltcg.py, whose linker wibo runs for Visual C++ .NET
2002 to 2008, and wine for 2010 and newer. Made by decompdecomp.
"""

import argparse
import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

import ninja_syntax

# Settings (decompdecomp wrote these for this game; change them if the game was built differently)
MSVC_VERSION = "6.0"  # every file's, unless config/<version>/file_compilers.json names another for it
CL_FLAGS = ["/nologo", "/c", "/O2", "/W3", "/GX"]  # /GX: C++ exceptions, as games of the time were built
# Link-time code generation (games built with /GL and /LTCG, many Xbox games): a unit whose driver in harness/ defines
# HarnessEntry compiles with CL_FLAGS plus /GL and links in harness mode (tools/ltcg.py); the rest compile with
# CL_FLAGS alone.
LTCG = False

ROOT = Path(__file__).resolve().parent.parent
os.chdir(ROOT)
parser = argparse.ArgumentParser(description="Writes build.ninja and objdiff.json")
parser.add_argument("version", help="game version (a directory in config/)")
parser.add_argument("--msvc", default=[], action="append",
                    help="Visual C++ directory (holds 6.0/Bin/CL.EXE, 10.0SP1/Bin/cl.exe, ...); several: the first "
                         "with MSVC_VERSION; not needed when every compiler is --own")
parser.add_argument("--wibo", default="", help="runs the Windows compilers on Linux and macOS")
parser.add_argument("--own", default=[], action="append",
                    help="a compiler of the user's own (a kit: decompdecomp's kits/): VERSION=RUNNER,CL[,INCLUDE...], "
                         "RUNNER wibo, wine or none")
parser.add_argument("--facts", action="store_true", help="only bring build/VERSION/configure.facts up to date (the "
                                                         "build runs this, see facts())")
args = parser.parse_args()
WINE_FROM = 14  # without $DECOMPNET_WINE_PACKS: the first Visual C++ wibo can't run (2015 and newer), which wine runs
# the --msvc folders whose compilers run through wine, not wibo (decompdecomp sets it from its toolchains' `wine`, as
# it sets $DECOMPNET_WINE: an environment variable, not an argument, so no configure.py is given one it doesn't know)
WINE_PACKS = "DECOMPNET_WINE_PACKS"
INCLUDES = "includes.txt"  # in a version's folder: more header folders, relative to it (decompdecomp's toolchains.py)

VERSION = args.version
# the user's own compilers by version: [runner, compiler, header folders...] (decompdecomp names those its kits have;
# a version no --own names is in the --msvc folders)
OWN = {own.split("=", 1)[0]: own.split("=", 1)[1].split(",") for own in args.own}
CONFIG = Path("config") / VERSION / "functions.json"
FILE_COMPILERS = CONFIG.parent / "file_compilers.json"  # {"src/auto/text_00401000.cpp": "7.1"}: files built with another
FILE_FLAGS = CONFIG.parent / "file_flags.json"  # {"src/auto/text_00401000.cpp": ["/Oy-"]}: files built with more flags
BUILD = Path("build") / VERSION
FACTS = BUILD / "configure.facts"


def q(argv: list[str]) -> str:
    return subprocess.list2cmdline(argv) if sys.platform == "win32" else shlex.join(argv)


# the Python the build's steps run with: on Windows python.exe, not the console-less pythonw.exe (under it, every
# compiler and linker a step starts opens a console window of its own)
_W = Path(sys.executable)
PYTHON = str(_W.with_name("python.exe")) if _W.name.lower() == "pythonw.exe" and _W.with_name("python.exe").is_file() \
    else sys.executable
PY = q([PYTHON]).replace("$", "$$")


def msvc(version: str) -> tuple[str, list[str]]:
    """A Visual C++ version's compiler and its header folders, from the first --msvc folder that has it: its own
    Include, then the ones its includes.txt names (a Windows SDK installed beside the pack), searched in that order."""
    if version in OWN:  # (a compiler of the user's own: an early Xbox game's, its XDK's)
        return OWN[version][1], OWN[version][2:]
    homes = [Path(d) / version for d in args.msvc]
    home, cl = next(((h, p) for h in homes for p in (h / "Bin" / "CL.EXE", h / "Bin" / "cl.exe") if p.exists()),
                    (None, None))
    if cl is None:
        if not args.msvc:
            sys.exit(f"configure: Visual C++ {version} isn't in any --msvc folder (none was given): check "
                     "file_compilers.json or MSVC_VERSION")
        sys.exit(f"configure: Visual C++ {version} isn't in {' or '.join(args.msvc)} (file_compilers.json or "
                 "MSVC_VERSION)")
    more = home / INCLUDES
    lines = more.read_text(encoding="utf-8").splitlines() if more.exists() else []
    extra = [os.path.normpath(home / line.strip()) for line in lines if line.strip()]
    if missing := [d for d in extra if not Path(d).is_dir()]:
        sys.exit(f"configure: Visual C++ {version}'s headers aren't where {more} says ({missing[0]}): install it again "
                 "in decompdecomp's Compilers & tools")
    return str(cl), [str(home / "Include"), *extra]


def pack_of(version: str) -> Path | None:
    """The --msvc folder a Visual C++ version comes from: the first that has it."""
    return next((Path(d) for d in args.msvc for p in (Path(d) / version / "Bin" / "CL.EXE",
                                                      Path(d) / version / "Bin" / "cl.exe") if p.exists()), None)


def runner(version: str) -> list[str]:
    """What runs a Visual C++ version's compiler here: nothing on Windows, else wibo, or wine for a pack decompdecomp
    says wine runs ($DECOMPNET_WINE_PACKS, folders separated by os.pathsep; without it, the versions from WINE_FROM
    on)."""
    if sys.platform == "win32":
        return []
    if version in OWN:
        runner = OWN[version][0]
        return [] if runner == "none" else ["--wine"] if runner == "wine" else ["--wrapper", args.wibo] if args.wibo else []
    wine_packs = {os.path.normcase(os.path.abspath(d)) for d in os.environ.get(WINE_PACKS, "").split(os.pathsep) if d}
    folder = pack_of(version)
    by_wine = os.path.normcase(os.path.abspath(folder)) in wine_packs if wine_packs and folder is not None else \
        int(version.split(".")[0]) >= WINE_FROM
    if not by_wine:
        return ["--wrapper", args.wibo] if args.wibo else []
    # wine itself is found when the file builds (compile.py: $DECOMPNET_WINE, $DECOMPNET_WINE_PREFIX): build.ninja
    # stays right whether or not wine was there when it was written
    return ["--wine"]


def linker_runner(version: str) -> list[str]:
    """What runs a Visual C++ version's linker and librarian for harness mode (tools/ltcg.py), as runner() does its
    compiler: wibo for .NET 2002 to 2008 (a pack's 7.0 to 9.0SP1; of the user's own, builds 13.x to 15.x and an XDK's,
    13.x too), else wine: 2010's linker needs a Windows function wibo doesn't have once it generates /GL code. A
    fixed list, never a try: a linker that stops half way leaves an empty DLL behind."""
    if sys.platform == "win32":
        return []
    if own := re.match(r"own-(\d+)\.", version):
        by_wibo = 13 <= int(own[1]) <= 15
    else:
        by_wibo = version.startswith("xdk") or 7 <= int(version.split(".")[0]) <= 9
    runs = runner(version)
    return runs if by_wibo and runs[:1] == ["--wrapper"] else ["--wine"]


def file_compilers() -> dict[str, str]:
    return json.loads(FILE_COMPILERS.read_text(encoding="utf-8")) if FILE_COMPILERS.exists() else {}


def file_flags() -> dict[str, list[str]]:
    return json.loads(FILE_FLAGS.read_text(encoding="utf-8")) if FILE_FLAGS.exists() else {}


def files(top: str, suffixes: tuple[str, ...]) -> list[Path]:
    return sorted(p for p in Path(top).rglob("*") if p.suffix.lower() in suffixes)


def source_of(unit: str) -> str:
    """A unit's source file: C++ (.cpp), or C (.c) in projects made before decompdecomp wrote C++."""
    cpp = Path("src") / "auto" / f"{unit}.cpp"
    return cpp.as_posix() if cpp.exists() or not cpp.with_suffix(".c").exists() else cpp.with_suffix(".c").as_posix()


def facts(headers: list[str], sources: list[str]) -> str:
    """What build.ninja is made from besides this file, the config and the compiler maps: which source files and
    headers there are, not what's in them. build.ninja depended on every one of them, so each edit of a source wrote
    the whole build again before compiling: on a game of 1,400 units, 3 s of every compile, an agent's or each of the
    permuter's variants (which judge in under one). Now the build brings this file up to date first (rule facts,
    restat): it changes, and configure runs, only when a file is added or removed."""
    return json.dumps({"headers": headers, "sources": sources}, indent=0) + "\n"


def write_facts(text: str) -> None:
    """Written only when it changes: its date is what tells ninja whether build.ninja is out of date."""
    if not FACTS.is_file() or FACTS.read_text(encoding="utf-8") != text:
        FACTS.parent.mkdir(parents=True, exist_ok=True)
        FACTS.write_text(text, encoding="utf-8")


def main() -> None:
    headers = [p.as_posix() for p in files("include", (".h", ".hpp"))]
    sources = [s.as_posix() for s in files("src", (".c", ".cpp"))]
    write_facts(facts(headers, sources))
    if args.facts:
        return
    info = json.loads(CONFIG.read_text(encoding="utf-8"))
    units = info["units"]
    # written aside and put in place whole: a configure that stops half way (a driver it can't read) leaves the last
    # build.ninja, so ninja runs this again and shows why
    with open("build.ninja.tmp", "w", encoding="utf-8") as f:
        n = ninja_syntax.Writer(f)
        n.rule("delink", f"{PY} tools/delink.py {CONFIG.as_posix()} {(BUILD / 'target').as_posix()}", restat=True)
        compiler = [PYTHON, "tools/compile.py", "--config", CONFIG.as_posix()]
        # The runner invokes the compiler and names.py separately: cmd /c misparsed quoted compiler paths.
        # $runner: what runs the file's compiler (wibo, wine or nothing: runner())
        n.rule("cl", q(compiler).replace("$", "$$") + " $runner --compiler $cl $includes --output $out "
               "--source $in -- " + q(CL_FLAGS).replace("$", "$$") + " $cflags")
        n.rule("configure", f"{PY} tools/configure.py " + q(sys.argv[1:]).replace("$", "$$"), generator=True)
        n.rule("facts", f"{PY} tools/configure.py " + q([*sys.argv[1:], "--facts"]).replace("$", "$$"), restat=True,
               description="configure: which files there are")

        targets = [(BUILD / "target" / f"{u}.obj").as_posix() for u in units]
        n.build(targets, "delink", [CONFIG.as_posix(), "tools/delink.py"])
        objs = []
        versions, more = file_compilers(), file_flags()
        harness, harness_files = set(), []
        if LTCG:  # ---- harness mode (tools/ltcg.py, tools/dll2coff.py)
            import ltcg

            def compiler_of(source: str):
                version = versions.get(source, MSVC_VERSION)
                cl, includes = msvc(version)
                # (the runner too: a harness object compiles through what runs its compiler, as its plain object
                # would; CL_FLAGS and the file's own kept apart, so ltcg.py can keep the file's /Ob if it has one)
                return cl, includes, CL_FLAGS, more.get(source, []), runner(version), linker_runner(version)

            harness, harness_files = ltcg.write_rules(
                n, units=list(units), source_of=source_of, build=BUILD, config=CONFIG, compiler_of=compiler_of, py=PY,
                headers=headers)
            objs += [(BUILD / Path(s).with_suffix(".obj")).as_posix() for s in sorted(harness)]
        # ---- end of harness mode
        for src in files("src", (".c", ".cpp")):
            if src.as_posix() in harness:
                continue
            obj = (BUILD / src.with_suffix(".obj")).as_posix()
            src_posix = src.as_posix()
            version = versions.get(src_posix, MSVC_VERSION)
            cl, includes = msvc(version)
            n.build(obj, "cl", src_posix, implicit=[*headers, CONFIG.as_posix(), "tools/compile.py", "tools/names.py"],
                    variables={"cl": q([cl]).replace("$", "$$"),
                               "includes": q([a for d in includes for a in ("--include", d)]).replace("$", "$$"),
                               "runner": q(runner(version)).replace("$", "$$"),
                               "cflags": q(more.get(src_posix, [])).replace("$", "$$")})
            objs.append(obj)
        n.build("all_source", "phony", objs)
        n.build("prepare", "phony", [*targets, *objs])
        # the whole program, from what src/ compiles to and the delinked functions (not the default: a build for
        # objdiff needs only the objects)
        # (each program where rebuild.py writes it: the game's DLLs too, functions.json's "modules")
        exes = [Path(info["exe"]).as_posix(), *(Path(m["exe"]).as_posix() for m in info.get("modules", []))]
        programs = [(BUILD / (Path(exe).relative_to("orig") if Path(exe).parts[0] == "orig" else Path(exe).name)).as_posix()
                    for exe in exes]
        n.rule("rebuild", f"{PY} tools/rebuild.py {CONFIG.as_posix()} {BUILD.as_posix()}")
        n.build(programs, "rebuild", [*targets, *objs],
                implicit=[CONFIG.as_posix(), *exes, "tools/rebuild.py", "tools/delink.py"])
        n.build("rebuild", "phony", programs)
        # The facts look again when a file they list changes, or a folder holding them does (a file added or
        # removed changes its folder's date: one added on its own was never seen), and change only when what they
        # say does (restat). Each is also a phony with no inputs, so one that's gone makes the facts out of date
        # instead of stopping ninja before configure could run ("needed by configure.facts, missing"); a phony,
        # not "always look", so a dry run (ForkProject._no_work) still says "no work to do" of a built object
        folders = sorted({p.as_posix() for top in ("src", "include") if Path(top).is_dir()
                          for p in (Path(top), *Path(top).rglob("*")) if p.is_dir()})
        looked_at = list(dict.fromkeys([*headers, *sources, *folders]))
        for p in looked_at:
            n.build(p, "phony")
        n.build(FACTS.as_posix(), "facts", looked_at, implicit=["tools/configure.py"])
        # (the harness files stay: configure reads what's in them, a driver's HarnessEntry and HARNESS-LINK lines)
        n.build("build.ninja", "configure", ["tools/configure.py", CONFIG.as_posix(), FACTS.as_posix(),
                                             *[p.as_posix() for p in (FILE_COMPILERS, FILE_FLAGS) if p.exists()],
                                             *harness_files])
        n.default(["prepare"])
    os.replace("build.ninja.tmp", "build.ninja")

    objdiff = {
        "$schema": "https://raw.githubusercontent.com/encounter/objdiff/main/config.schema.json",
        "custom_make": "ninja", "custom_args": [], "build_target": False, "build_base": True,
        "watch_patterns": ["*.c", "*.cpp", "*.h", "*.hpp"],
        "units": [{"name": u, "target_path": (BUILD / "target" / f"{u}.obj").as_posix(),
                   "base_path": (BUILD / "src" / "auto" / f"{u}.obj").as_posix(),
                   "metadata": {"source_path": source_of(u), "complete": False}} for u in units],
    }
    Path("objdiff.json").write_text(json.dumps(objdiff, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
