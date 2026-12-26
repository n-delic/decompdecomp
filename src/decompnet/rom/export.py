"""Export a ROM project as a rebuildable source tree: the base for ports and mods.

The tree is a normal decomp project. splat's assembly for every function and all data (with the project's names),
the matched functions as C, a linker script and a build script that rebuilds the game's image and checks it against
the original byte for byte. A matched function is its own object, compiled exactly the way decompdecomp verified it;
the rest are assembled, each run of them that follow one another as one object. Data stays labeled assembly; a matched function's own constants (strings,
jump tables) are mapped onto the game's copy at the addresses the matcher verified, so nothing is duplicated.

Anyone can keep working on it outside decompdecomp: edit src/, run build.py, and the build says whether it still
matches.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
from io import BytesIO
from pathlib import Path

import yaml
from elftools.elf.elffile import ELFFile

from .. import toolchains
from ..elfobj import _function_symbols, unmangle
from ..forks import csource
from ..hostenv import NO_WINDOW, console_python
from ..limits import capped
from ..project import compiler_for
from . import match
from .symbols import AUTO_NAME

_ADDR_COMMENT = re.compile(r"/\*\s*([0-9A-F]+)\s+([0-9A-F]{8})\b")
_BSS_COMMENT = re.compile(r"/\*\s*([0-9A-F]{8})\s*\*/\s*\.space")
_DEFINES = re.compile(r"^\s*(?:glabel|dlabel|jlabel|alabel|ehlabel)\s+(\w+)|^\s*\.globl\s+(\w+)|^\s*(\w+):", re.M)
DISCARD = ["*(.reginfo)", "*(.MIPS.abiflags)", "*(.MIPS.options)", "*(.pdr)", "*(.comment)", "*(.mdebug*)",
           "*(.gnu.attributes)", "*(.note*)", "*(.gptab.*)"]


class ExportError(RuntimeError):
    pass


CONTEXT_INCLUDE = re.compile(r'^[ \t]*#[ \t]*include[ \t]*"context\.h"', re.M)


def exported_source(prelude: str, include: str, source: str) -> str:
    """A matched function's file in the export: its header first, as the judge compiled it. The judge offers the
    shared header as context.h, and some agents include it themselves: the export's header has the project's own
    name (common.h), so their #include "context.h" names that instead (#4: Champions of Norrath's export stopped
    at "context.h: No such file or directory"). Including it twice is what the judge compiled too."""
    return f'{prelude}#include "{include}"\n\n{CONTEXT_INCLUDE.sub(f"#include \"{include}\"", source.strip())}\n'


def _defined_functions(obj: bytes, syms) -> list[str]:
    """Every function defined in a compiled object, with C++ names turned back into the game's."""
    obj = unmangle(obj, lambda n: n in syms.by_name or bool(AUTO_NAME.match(n)))
    return list(_function_symbols(ELFFile(BytesIO(obj))))


def _first_address(path: Path) -> tuple[int | None, int | None]:
    """(ROM offset, VRAM) of the first instruction or data word in a splat assembly file."""
    text = path.read_text(errors="replace", encoding="utf-8")
    m = _ADDR_COMMENT.search(text)
    if m:
        return int(m.group(1), 16), int(m.group(2), 16)
    m = _BSS_COMMENT.search(text)
    if m:
        return None, int(m.group(1), 16)
    return None, None


def _symbol_lines(net, proj) -> list[str]:
    """symbol_addrs.txt entries for every function and every named symbol, so splat writes the project's names. A
    function's size too: spimdisasm ends a function with a switch at its first return, and the import put the cases
    back (split.merge_switch_cases: a PSP game's GCC and EE-GCC 3.2 load jump tables that way), so splat must too."""
    syms = net.symbols(proj["id"])
    funcs = {r["vram"]: r for r in net.store.all("SELECT name, vram, size FROM functions WHERE project_id=?", proj["id"])}
    lines = []
    for vram, r in sorted(funcs.items()):
        lines.append(f"{r['name']} = 0x{vram:08X}; // type:func size:0x{r['size']:X}")
    for s in sorted(syms.by_name.values(), key=lambda s: s.address):
        if s.address in funcs or AUTO_NAME.match(s.name):
            continue
        lines.append(f"{s.name} = 0x{s.address:08X};")
    return lines


def _segments(config: dict) -> list[dict]:
    """Segments in ROM order with start/end offsets."""
    raw = config.get("segments", [])
    starts = []
    for seg in raw:
        starts.append(seg[0] if isinstance(seg, list) else seg.get("start"))
    out = []
    for i, seg in enumerate(raw):
        start = starts[i]
        end = next((s for s in starts[i + 1:] if s is not None), None)
        if isinstance(seg, list):
            if len(seg) == 1:
                continue  # the end marker
            seg = {"start": seg[0], "type": seg[1], "name": seg[2] if len(seg) > 2 else f"{seg[0]:X}"}
        out.append(dict(seg) | {"start": start, "end": end})
    return out


def export_rom(net, slug: str, out: Path, console, log=print) -> dict:
    """Write the rebuildable tree to `out`, build it once and report: {"path", "identical", "matched", ...}.
    `console` (consoles/) says its processor's assembler flags, the image's extension, its assembly's preamble."""
    from ..consoles import EXPORT

    proj = net._project(slug)
    cfg = net.cfg(proj)
    if EXPORT not in console.features:
        raise ExportError(f"exporting a rebuildable project isn't supported for {console.name or 'this console'} yet")
    work = Path(proj["root"])
    configs = sorted(work.glob("*.yaml"))
    if not configs:
        raise ExportError("this project has no splat configuration to export from")
    image_name = cfg["rom"]["file"]
    image = (work / image_name).read_bytes()

    if out.exists():
        keep = {".git"}
        for child in out.iterdir():
            if child.name not in keep:
                shutil.rmtree(child) if child.is_dir() else child.unlink()
    out.mkdir(parents=True, exist_ok=True)

    # 1. splat again, with the project's names
    log("writing the assembly with the project's names (splat)")
    shutil.copyfile(configs[0], out / "splat.yaml")
    shutil.copyfile(work / image_name, out / image_name)
    for extra in ("reloc_addrs.txt",):
        if (work / extra).exists():
            shutil.copyfile(work / extra, out / extra)
    (out / "symbol_addrs.txt").write_text("\n".join(_symbol_lines(net, proj)) + "\n", encoding="utf-8")
    res = subprocess.run([console_python(), "-m", "splat", "split", "splat.yaml"], cwd=out, capture_output=True,
                         text=True, encoding="utf-8", errors="replace", creationflags=NO_WINDOW)
    if res.returncode != 0:
        raise ExportError("splat failed:\n" + (res.stdout + res.stderr)[-1500:])
    for generated in (out / "src").glob("*.c"):
        generated.unlink()  # splat's INCLUDE_ASM files: this tree builds one object per function instead
    for ld in out.glob("*.ld"):
        ld.rename(out / f"splat-{ld.name}")

    # 2. which function is where, and which are matched
    rows = {r["vram"]: r for r in net.store.all("SELECT * FROM functions WHERE project_id=?", proj["id"])}
    units = net._unit_contexts(proj["id"])
    header = net._context(proj["id"])["header"]
    (out / "include").mkdir(exist_ok=True)
    (out / "include" / "common.h").write_text(header, encoding="utf-8")
    for u in units:
        (out / "include" / f"common_{u}.h").write_text(net._context(proj["id"], u)["header"], encoding="utf-8")
    for path in (out / "asm").glob("**/*.s"):  # what GNU as can't read as spimdisasm writes it, as raw words
        text = path.read_text(encoding="utf-8")
        if (raw := console.export_asm(text)) != text:
            path.write_text(raw, encoding="utf-8")
    functions = []
    for path in sorted((out / "asm" / "nonmatchings").glob("**/*.s")):
        rom_off, vram = _first_address(path)
        if vram is None:
            continue
        functions.append({"name": path.stem, "seg": path.parent.name, "vram": vram, "rom": rom_off,
                          "asm": path.relative_to(out).as_posix()})
    functions.sort(key=lambda f: f["vram"])

    syms = net.symbols(proj["id"])
    objects, private, as_fallback, exported_sources = [], [], [], {}
    for f in functions:
        row = rows.get(f["vram"])
        f["obj_asm"] = f"build/{Path(f['asm']).with_suffix('.o').as_posix()}"
        if row is None or row["status"] != "matched" or not row["matched_source"]:
            f["kind"] = "asm"
            continue
        unit = net._effective_unit(row, units)
        hdr = net._context(proj["id"], unit)["header"]
        source = row["matched_source"]
        compiled = net._compile(proj, hdr, source, row)
        if not compiled.ok:
            as_fallback.append((f["name"], "doesn't compile any more"))
            f["kind"] = "asm"
            continue
        extra = [n for n in _defined_functions(compiled.obj, syms) if n != row["name"]]
        if extra:
            # Older batched matches saved every function in the batch as each one's source (#420): drop the other
            # definitions and verify this function still compiles and matches on its own.
            trimmed = csource.without(source, extra)
            if trimmed != source:
                alone = net._compile(proj, hdr, trimmed, row)
                if alone.ok:
                    source, compiled = trimmed, alone
                    extra = [n for n in _defined_functions(compiled.obj, syms) if n != row["name"]]
        if extra:
            as_fallback.append((f["name"], "defines other functions too"))
            f["kind"] = "asm"
            continue
        linked = match.link(compiled.obj, row["name"], net._rom_target(row), syms, net.reader(proj, row))
        if not linked.exact:
            as_fallback.append((f["name"], "no longer matches"))
            f["kind"] = "asm"
            continue
        bases, ok = {}, True
        for section, offsets in linked.placements.items():
            base = {addr - off for off, addr in offsets.items()}
            if len(base) != 1:
                ok = False
                break
            bases[section] = base.pop()
        if not ok:
            as_fallback.append((f["name"], "its own data isn't laid out like the game's"))
            f["kind"] = "asm"
            continue
        src = out / "src" / f["seg"] / f"{f['name']}.{'cpp' if compiled.language == 'c++' else 'c'}"  # as it compiled
        src.parent.mkdir(parents=True, exist_ok=True)
        include = "common.h" if not unit else f"common_{unit}.h"
        prelude = toolchains.get(compiler_for(cfg, row["vram"])["toolchain"]).prelude
        src.write_text(exported_source(prelude, include, source), encoding="utf-8")
        exported_sources[f["vram"]] = source
        f["kind"] = "c"
        f["src"] = src.relative_to(out).as_posix()
        f["obj"] = f"build/src/{f['seg']}/{f['name']}.o"
        private += [(f["obj"], section, base) for section, base in bases.items()]

    # 3. everything else splat wrote: entry code, data, bss, binary blobs
    config = yaml.safe_load((out / "splat.yaml").read_text(encoding="utf-8"))
    segments = _segments(config)
    pieces = []  # (segment name, vram or None, rom offset or None, object, sections)
    for path in sorted((out / "asm").glob("*.s")) + sorted((out / "asm" / "data").glob("**/*.s")):
        rom_off, vram = _first_address(path)
        obj = f"build/{path.relative_to(out).with_suffix('.o').as_posix()}"
        objects.append({"kind": "asm", "src": path.relative_to(out).as_posix(), "obj": obj})
        pieces.append((path, vram, rom_off, obj))
    blobs = []
    for seg in segments:
        if seg.get("type") == "bin":
            name = seg.get("name") or f"{seg['start']:X}"
            blob = out / "assets" / f"{name}.bin"
            if not blob.exists():
                blob.parent.mkdir(exist_ok=True)
                blob.write_bytes(image[seg["start"]:seg["end"] or len(image)])
            stub = f"asm/bin/{name}.s"
            obj = f"build/asm/bin/{name}.o"
            objects.append({"kind": "asm", "src": stub, "obj": obj})
            blobs.append((seg, obj, stub, f"assets/{name}.bin"))

    # 4. what the linker needs: segments, pieces, functions, symbols (build.py writes game.ld from it)
    defined = set()
    for path in (out / "asm").glob("**/*.s"):
        defined.update(next(x for x in m.groups() if x) for m in _DEFINES.finditer(path.read_text(errors="replace",
                                                                                                  encoding="utf-8")))
    defined.update(f["name"] for f in functions)
    layout = []
    for seg in segments:
        kind = seg.get("type")
        name = re.sub(r"\W", "_", str(seg.get("name") or f"{seg['start']:X}"))
        if kind == "header" or (kind == "hasm" and "vram" not in seg):
            layout.append({"name": name, "kind": "raw", "start": seg["start"], "objects": [f"build/asm/{seg.get('name', 'header')}.o"]})
        elif kind == "bin":
            _, obj, stub, blob = next(b for b in blobs if b[0] is seg)
            layout.append({"name": name, "kind": "raw", "start": seg["start"], "objects": [obj], "stub": stub,
                           "incbin": blob})
        elif kind == "code":
            vram, start, end = int(seg["vram"]), int(seg["start"]), seg["end"] or 1 << 32
            data, bss = [], []
            for path, pv, prom, obj in pieces:
                if prom is not None and start <= prom < end:
                    data.append({"vram": pv, "obj": obj})
                elif prom is None and pv is not None and vram <= pv and path.name.endswith(".bss.s"):
                    bss.append({"vram": pv, "obj": obj})
            bss_vram = next((int(sub["vram"]) for sub in seg.get("subsegments", [])
                             if isinstance(sub, dict) and sub.get("type") == "bss" and "vram" in sub), None)
            layout.append({"name": name, "kind": "code", "start": start, "end": seg["end"], "vram": vram,
                           "bss_vram": bss_vram, "bss_size": int(seg.get("bss_size") or 0),
                           "pieces": sorted(data, key=lambda d: d["vram"]), "bss": sorted(bss, key=lambda d: d["vram"])})
    absolute = {s.name: s.address for s in syms.by_name.values() if s.name not in defined}
    for auto in ("undefined_syms_auto.txt", "undefined_funcs_auto.txt"):
        p = out / auto
        if p.exists():
            for m in re.finditer(r"^\s*(\w+)\s*=\s*(0x[0-9A-Fa-f]+)\s*;", p.read_text(encoding="utf-8"), re.M):
                if m.group(1) not in defined:
                    absolute.setdefault(m.group(1), int(m.group(2), 16))
    # automatic names matched C uses that no symbol has (a twin's data, D_088EA738): the judge reads their address
    # from the name (SymbolTable.resolve), and so does the link
    for f in functions:
        if f["kind"] == "c":
            for word in set(re.findall(r"\b[A-Za-z]\w*_[0-9A-Fa-f]{1,8}\b", exported_sources[f["vram"]])):
                if (m := AUTO_NAME.match(word)) and word not in defined:
                    absolute.setdefault(word, int(m.group(1), 16))
    fn_json = []
    for f in functions:
        entry = {"name": f["name"], "seg": f["seg"], "vram": f["vram"], "rom": f["rom"], "asm": f["asm"]}
        if f["kind"] == "c":
            entry["c"] = f["src"]
            entry["own"] = {sec: base for (obj, sec, base) in private if obj == f["obj"]}
        fn_json.append(entry)

    # 5. build description, build script, objdiff, docs
    ext = console.image_ext
    base = f"baserom{ext}"
    (out / image_name).rename(out / base)
    yml = out / "splat.yaml"
    yml.write_text(re.sub(r"(^\s*target_path:\s*).*$", rf"\g<1>{base}", yml.read_text(encoding="utf-8"), count=1, flags=re.M),
                   encoding="utf-8")
    build = {
        "title": proj["name"], "platform": console.id, "image": base, "output": f"build/game{ext}",
        "sha1": hashlib.sha1(image).hexdigest(), "compiler": cfg["compiler"],
        "compiler_ranges": cfg.get("compiler_ranges") or [], "gp": cfg.get("gp") or 0,
        "big_endian": console.big_endian, "asm_preamble": console.asm_preamble,
        "as_flags": [*console.as_flags, "-G0", "-no-pad-sections", "-I", "include"],
        "ld_flags": ["-EB" if console.big_endian else "-EL", "--no-check-sections"],
        "assembly": objects, "segments": layout, "functions": fn_json,
        "symbols": {k: v for k, v in sorted(absolute.items(), key=lambda kv: kv[1])},
    }
    (out / "build.json").write_text(json.dumps(build, indent=1), encoding="utf-8")
    shutil.copyfile(Path(__file__).with_name("export_build.py"), out / "build.py")
    units_json = []
    for f in functions:
        unit = {"name": f"{f['seg']}/{f['name']}", "target_path": f["obj_asm"],
                "metadata": {"complete": f["kind"] == "c", "source_path": f.get("src")}}
        if f["kind"] == "c":
            unit["base_path"] = f["obj"]
        units_json.append(unit)
    (out / "objdiff.json").write_text(json.dumps({"build_base": False, "build_target": False, "units": units_json}, indent=2),
                                      encoding="utf-8")
    matched = sum(1 for f in functions if f["kind"] == "c")
    _write_docs(out, proj["name"], console.name, base, matched, len(functions), as_fallback)
    # everything made from the game itself stays local: build.py regenerates it from your copy
    (out / ".gitignore").write_text("build/\nbaserom*\nasm/\nassets/\n*.ld\n*_auto.txt\n.splat/\n*.d\n",
                                    encoding="utf-8")

    # 6. prove it
    log("building the exported project to check it rebuilds the game byte for byte")
    proc = subprocess.run(capped([console_python(), "build.py"]), cwd=out, capture_output=True, text=True, timeout=3600,
                          encoding="utf-8", errors="replace", creationflags=NO_WINDOW)
    identical = proc.returncode == 0 and "identical" in proc.stdout
    if not identical:
        log((proc.stdout + proc.stderr)[-3000:])
    return {"path": str(out), "identical": identical, "matched": matched, "functions": len(functions),
            "fallback": as_fallback, "log": (proc.stdout + proc.stderr)[-3000:]}


def _write_docs(out: Path, title: str, console_name: str, base: str, matched: int, total: int, fallback) -> None:
    notes = "".join(f"\n- `{n}`: kept as assembly, {why}" for n, why in fallback)
    (out / "README.md").write_text(f"""# {title} (decompilation)

A matching decompilation of {title} for the {console_name}, started with [decompdecomp](https://github.com/decompteam/decompdecomp).
{matched} of {total} functions are C that compiles to exactly the original code; the rest are still assembly.
`build.py` rebuilds the game from this tree and checks it against your original, byte for byte.

## Build

1. Put your own copy of the game here as `{base}` (it is in `.gitignore`; never commit it).
2. `python3 build.py` (it uses decompdecomp's period compiler and assembler, so decompdecomp must be installed).

## Layout

| Path | What it is |
| :-- | :-- |
| `src/<segment>/<function>.c` | Decompiled functions, one per file, each matching the original. |
| `asm/nonmatchings/` | Assembly of every function (the target for the decompiled ones). |
| `asm/data/`, `asm/*.s`, `assets/` | Data, start-up code and binary parts, still as assembly or binary. |
| `include/common.h` | Types, structs and prototypes worked out so far. |
| `game.ld` | Places every function and data block at its original address. |
| `build.json`, `build.py` | How each file is built, and the build. |
| `objdiff.json` | Per-function units for [objdiff](https://github.com/encounter/objdiff) (`python3 build.py targets` makes their targets). |

Keep going with any tool: write a function in C under `src/`, add it to `build.json` (see the existing entries),
run `build.py`. When it says *identical*, the function matches. This is the base for ports and mods: once
everything is C, the game can be rebuilt, changed and moved to other platforms.

The game's code and data belong to their rights holder: keep this tree to yourself unless you have the right to
share it.{chr(10) + chr(10) + '## Notes' + notes if notes else ''}
""", encoding="utf-8")
    (out / "AGENTS.md").write_text("""# Working on this decompilation

- Goal: C that the original compiler turns into exactly the original bytes. `python3 build.py` must end with
  "identical".
- Pick a function from `asm/nonmatchings/`, write it as `src/<segment>/<name>.c` (one function, `#include
  "common.h"` first), add an entry `{"kind": "c", "src": ..., "obj": ...}` to `build.json` objects and point the
  function's line in `game.ld` at the new object.
- Shared types and prototypes go in `include/common.h`. Never edit `baserom*`, `asm/` or the addresses in
  `game.ld` to force a match.
""", encoding="utf-8")
