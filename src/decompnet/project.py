"""The compiler a ROM project builds each function with: its compile command, from the project's config."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
from collections import OrderedDict
from pathlib import Path

from . import kits, linuxvm, toolchains, wsl
from .compiler import CompilerConfig

# Settings parsed, by their text: a PC game's are about 200 KB, and one request read them 4 to 12 times (a range
# check after a match, 462 times); a deep search read a MIPS game's 366 KB again for every candidate, about 3 ms
# each time. Each change of a project's settings is a new text, so old versions fall out as the least recently used.
# Sized for every project of a home, not a few: with 16 kept (first in, first out), a home with 299 projects and
# threads going through all of them parsed settings again on nearly every read, 28% of the app's processor time.
SETTINGS_KEPT = 1024
SETTINGS_KEPT_BYTES = 64 * 1024 * 1024  # text kept; the parsed copies are a few times this
_settings: OrderedDict[str, dict] = OrderedDict()
_settings_bytes = 0
_settings_lock = threading.Lock()

_RUST_DRIVERS = {
    "consoles/n64/sn64.py": ("sn64", "DECOMP_RUST_SN64", "--cc"),
}
_RUST_DRIVER_DISABLED = ("0", "off", "false", "no")
_RUST_DRIVER_PROBED: dict[tuple[str, str], bool] = {}
_RUST_DRIVER_LOCK = threading.Lock()


def _rust_driver_gateway(driver_rel: str) -> tuple[Path, str] | None:
    """Return `(gateway_exe, subcommand)` when `driver_rel` has a Rust subcommand enabled and supported."""
    spec = _RUST_DRIVERS.get(driver_rel)
    if spec is None:
        return None
    subcommand, env_var, marker = spec
    if os.environ.get(env_var, "").strip().lower() in _RUST_DRIVER_DISABLED:
        return None
    from .app import mcp_gateway
    from .hostenv import NO_WINDOW

    exe = mcp_gateway.program()
    if exe is None or not exe.is_file():
        return None
    key = (str(exe), subcommand)
    with _RUST_DRIVER_LOCK:
        supported = _RUST_DRIVER_PROBED.get(key)
    if supported is None:
        try:
            reply = subprocess.run(
                [str(exe), subcommand, "--help"],
                capture_output=True, text=True, timeout=5, check=False, creationflags=NO_WINDOW,
            )
            supported = reply.returncode == 0 and marker in (reply.stdout + reply.stderr)
        except (OSError, subprocess.SubprocessError):
            supported = False
        with _RUST_DRIVER_LOCK:
            _RUST_DRIVER_PROBED[key] = supported
    return (exe, subcommand) if supported else None


def settings(text: str) -> dict:
    """A project's parsed settings, shared by everyone who reads the same version of them: read it, never change it
    (code that edits a copy parses its own, json.loads(proj["config"]))."""
    global _settings_bytes
    hash(text)  # hashed once per string (a config is up to megabytes), before anything else
    # A hit takes no lock: the dict's get and move_to_end are each atomic under the interpreter lock. Taking ours here
    # made every thread queue behind one that held it while it waited for the interpreter (an overview request was
    # caught waiting on this line in 36 of 213 stalled samples).
    parsed = _settings.get(text)
    if parsed is not None:
        try:
            _settings.move_to_end(text)
        except KeyError:
            pass  # (another thread evicted it meanwhile: the parse we hold is still this text's)
        return parsed
    parsed = json.loads(text)
    with _settings_lock:
        if not _settings:
            _settings_bytes = 0  # (tests clear the cache directly)
        if text not in _settings:
            _settings[text] = parsed
            _settings_bytes += len(text)
            while len(_settings) > 1 and (len(_settings) > SETTINGS_KEPT or _settings_bytes > SETTINGS_KEPT_BYTES):
                gone, _ = _settings.popitem(last=False)  # the least recently read version
                _settings_bytes -= len(gone)
    return parsed


def function_compiler_key(function):
    """Portable identity for an entry, including images mapped at more than one RAM address."""
    row=dict(function)
    offset=row.get('rom_offset',row.get('rom'))
    return f"{offset}:{row['vram']}" if offset is not None else None


def compiler_for(cfg: dict, vram: int | None, function=None) -> dict:
    """The original entry's verified profile, else its address range's or the project's default.
    `function` distinguishes overlays sharing RAM addresses; exported entries spell rom_offset as rom."""
    if function is not None:
        row=dict(function)
        row.setdefault('vram',vram)
        offset=row.get('rom_offset',row.get('rom'))
        profiles=cfg.get('function_compilers') or {}
        own=(profiles.get(function_compiler_key(row)) or profiles.get(str(offset))) if offset is not None else next(
            (p for p in profiles.values() if p.get('function')==row.get('name') and p.get('vram')==vram),None)
        if own and own.get('vram')==vram:
            return {**cfg['compiler'],'toolchain':own['toolchain'],'flags':own['flags']}
    for r in cfg.get("compiler_ranges") or []:
        if vram is not None and r["start"] <= vram < r["end"]:
            return {**cfg["compiler"], "toolchain": r["toolchain"], "flags": r["flags"]}
    return cfg["compiler"]


def unknown_compiler_message(toolchain: str) -> str:
    """What a project whose config names a compiler decompdecomp doesn't have says wherever it surfaces (compiling,
    autopilot): what's wrong and the one thing to do about it. The registry's own "known: ..." list named 50 ids and
    no way out (#118: a project from another tool opened with that error)."""
    return (f"this project's compiler {toolchain!r} isn't one decompdecomp has: pick a compiler in this project's "
            "Settings, then try again")


def compiler_config(root: Path, cfg: dict) -> CompilerConfig:
    """Build the sandboxed compile command for a project.

    Either `cmd` (a full command with {src} {obj} {include} placeholders) or `toolchain` (a registry id,
    see toolchains.toml) plus optional `flags`. With a toolchain, `{tc}` expands to its install directory,
    which is mounted read-only into the sandbox together with any runtime it requires."""
    c = cfg["compiler"]
    if (own := kits.own_compiler(c.get("toolchain", ""))) is not None and not own.like:
        return _own_config(root, c, own)
    ro_paths = [str((root / p).resolve()) for p in c.get("ro_paths", [])]
    runtime32 = None
    assembly_preprocess, assembly_compile = (), ()
    linux = False
    vm = False
    prelude, cplusplus, intrinsics = "", False, ""
    source_extension = "c"
    if "toolchain" in c:
        try:
            tc = toolchains.get(own.like if own else c["toolchain"])  # (a copy of the user's runs as its pack does)
        except toolchains.ToolchainError:
            raise toolchains.ToolchainError(unknown_compiler_message(c["toolchain"])) from None
        prelude, cplusplus, intrinsics = tc.prelude, tc.cplusplus, tc.intrinsics
        source_extension = tc.source_extension
        vm = tc.via_vm
        linux = tc.via_wsl  # Windows: a Linux toolchain, run inside WSL 2
        if linux and not (ok := wsl.status())[0]:
            raise toolchains.ToolchainError(f"{tc.name} is a Linux program: on Windows it runs in WSL 2. {ok[1]}")
        dirs = ((own.root, *(toolchains.require(d, linux) for d in tc.requires)) if own
                else toolchains.runtime_dirs(tc.id))
        driver = Path(__file__).parent / tc.driver if tc.driver else None
        if driver:
            dirs = (*dirs, driver.parent)
        try:
            if vm:
                where_tools = linuxvm.prepare_tools(dirs)
            elif linux:
                skip = {d.name: toolchains.get(d.name).wsl_skip for d in dirs if d.name in toolchains.registry()}
                where_tools = wsl.prepare_tools(dirs, skip)
            else:
                where_tools = tuple(str(directory) for directory in dirs)
        except (OSError, subprocess.SubprocessError, linuxvm.VMError) as error:
            raise toolchains.ToolchainError(f"{tc.name} couldn't prepare its compiler runtime: {error}") from None
        tc_dir = where_tools[0]
        ro_paths += [str(d) for d in dirs]
        optional = {} if (vm or linux) else {tid: str(toolchains.path(tid)) for tid in tc.optional
                                              if toolchains.installed(tid) is not None}
        ro_paths += list(optional.values())
        if "runtime-i386" in tc.requires and not linux and not vm:  # in WSL its programs bring the runtime themselves
            runtime32 = str(toolchains.require("runtime-i386"))
        flags = c.get("flags", tc.flags)
        if c.get("cmd"):
            base = c["cmd"]
        elif tc.cmd:  # a full template ({flags} expands to the flags)
            base = [x for a in tc.cmd for x in (flags if a == "{flags}" else [a])]
        else:
            base = [*tc.cc, *flags, "-I{include}", "{src}", "-o", "{obj}"]
        # The bundled Mac app owns a supported Python; /usr/bin/python3 may still be 3.9 and cannot run maspsx.
        # Linux sandboxes and WSL use their own python3, not a host interpreter outside their mounts.
        python = sys.executable if sys.platform == "darwin" and not vm else "python3"
        def resolve(template):
            expanded=[x for a in template for x in (flags if a=="{flags}" else [a])]
            result=[a.replace("{tc}",tc_dir).replace("{python}",python) for a in expanded]
            if driver:result=[a.replace("{driver}",where_tools[-1]+"/"+driver.name) for a in result]
            for dep,where in zip(tc.requires,where_tools[1:]):
                result=[a.replace(f"{{tc:{dep}}}",where) for a in result]
            for dep in tc.optional:
                mark=f"{{tc?:{dep}}}"
                result=[(a.replace(mark,optional[dep]) if dep in optional else "") if mark in a else a for a in result]
            return result
        cmd=resolve(base)
        # An absent optional C++ frontend expands to an empty argument.
        if cplusplus and "--cxx" in cmd and cmd[cmd.index("--cxx") + 1:][:1] == [""]:
            cplusplus = False
        if not vm and not linux and not c.get("cmd") and tc.driver and len(base) >= 2 and base[0] == "{python}" and base[1] == "{driver}":
            if (rust_driver := _rust_driver_gateway(tc.driver)) is not None:
                gw_exe, subcommand = rust_driver
                extra = ["--python", python] if "--native" in base else []
                cmd = [str(gw_exe), subcommand, *extra, *cmd[2:]]
                for folder in dict.fromkeys((str(gw_exe.parent), str(gw_exe.resolve().parent))):
                    if folder not in ro_paths:
                        ro_paths.append(folder)
        prelude = prelude.replace("{tc}", tc_dir)  # agbcp's prelude names its STLport headers' folders
        assembly_preprocess=tuple(resolve(tc.assembly_preprocess))
        assembly_compile=tuple(resolve(tc.assembly_compile))
    else:
        cmd = list(c["cmd"])
    return CompilerConfig(
        cmd=cmd, assembly_preprocess=assembly_preprocess, assembly_compile=assembly_compile,
        timeout=float(c.get("timeout", 15)),
        sandbox=c.get("sandbox", "auto"),

        ro_paths=tuple(ro_paths),
        include_dirs=tuple(str((root / p).resolve()) for p in c.get("include_dirs", [])),
        runtime32=runtime32,
        wsl=linux,
        linux_vm=vm,
        prelude=prelude,
        intrinsics=intrinsics,
        cplusplus=cplusplus, source_extension=source_extension,
    )


def _own_config(root: Path, c: dict, own: kits.OwnCompiler) -> CompilerConfig:
    """A compiler in the user's own kit copy (kits.OwnCompiler), run where it is: its exe through the runner it needs
    (wibo for a Windows program off Windows), its copy mounted read-only in the sandbox, the copy's headers searched
    after the project's own. Nothing is copied. shortcut: GCC-style arguments (-c, -I, -o), which every ROM kit
    compiler so far takes; a Visual C++ kit in ROM mode would need its own argument style on OwnCompiler."""
    if own.runner == "wine":
        raise toolchains.ToolchainError(f"{own.name} needs wine, which ROM-mode compiling doesn't run yet: use a "
                                        "compiler of that SDK that runs natively or through wibo")
    runner = []
    if own.runner == "wibo" and sys.platform != "win32":
        runner = [str(toolchains.ensure("wibo", log=lambda *_: None) / "wibo")]
    cmd = [*runner, str(own.exe), *own.args, *c.get("flags", own.flags), *(f"-I{d}" for d in own.includes),
           "-I{include}", "{src}", "-o", "{obj}"]
    ro = [str((root / p).resolve()) for p in c.get("ro_paths", [])]
    ro += [str(own.root or own.exe.parent), *map(str, own.includes), *([str(Path(runner[0]).parent)] if runner else [])]
    return CompilerConfig(
        cmd=cmd, timeout=float(c.get("timeout", 15)), sandbox=c.get("sandbox", "auto"), ro_paths=tuple(dict.fromkeys(ro)),
        include_dirs=tuple(str((root / p).resolve()) for p in c.get("include_dirs", [])))
