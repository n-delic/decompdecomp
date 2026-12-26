"""Export a Game Boy Advance project as a rebuildable source tree: the base for ports and mods.

Like export.py for MIPS games: luvdis's assembly (with the project's names) for everything not decompiled yet, the
matched functions as C built with agbcc (or each one's own compiler: old_agbcc), and a linker script that puts every
piece at its address in the ROM. The build links it with the Arm GNU toolchain and checks the result against your
copy, byte for byte. The assembly is made from the game, so it stays out of git: build.py regenerates it from your
copy with luvdis.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

from ...arch import arm
from ...forks import csource
from ...limits import capped
from ...project import compiler_for
from ...rom.export import _defined_functions
from ...rom.symbols import AUTO_NAME
from .split import BASE


def export_gba(net, slug: str, out: Path, log=print) -> dict:
    proj = net._project(slug)
    cfg = net.cfg(proj)
    work = Path(proj["root"])
    image = (work / cfg["rom"]["file"]).read_bytes()
    if out.exists():
        for child in out.iterdir():
            if child.name != ".git":
                shutil.rmtree(child) if child.is_dir() else child.unlink()
    out.mkdir(parents=True, exist_ok=True)

    rows = net.store.all("SELECT * FROM functions WHERE project_id=? ORDER BY vram", proj["id"])
    syms = net.symbols(proj["id"])
    units = net._unit_contexts(proj["id"])
    (out / "include").mkdir(exist_ok=True)
    (out / "include" / "common.h").write_text(net._context(proj["id"])["header"], encoding="utf-8")

    log("checking the matched functions and writing them as C")
    functions, fallback = [], []
    for row in rows:
        thumb = "arm_func_start" not in (row["asm"] or "")
        f = {"name": row["name"], "addr": row["vram"], "size": len(row["target"]), "thumb": thumb}
        functions.append(f)
        if row["status"] != "matched" or not row["matched_source"]:
            continue
        source, why = _check_c(net, proj, row, thumb, units, syms)
        if why:
            fallback.append((row["name"], why))
            continue
        src = out / "src" / f"{row['name']}.c"
        src.parent.mkdir(exist_ok=True)
        src.write_text(f'#include "common.h"\n\n{source.strip()}\n', encoding="utf-8")
        f["c"] = src.relative_to(out).as_posix()
        if (own := compiler_for(cfg, row["vram"])) != cfg["compiler"]:
            f["compiler"] = own  # a function or range given another compiler (old_agbcc) or flags: built with them

    names = {f["name"] for f in functions}
    symbols = {s.name: s.address for s in syms.by_name.values() if s.name not in names and not AUTO_NAME.match(s.name)}
    # luvdis writes the project's names: every function by name, ARM or Thumb
    (out / "functions.cfg").write_text("# [arm_func|thumb_func] <address> <name>: read by luvdis in build.py\n" + "".join(
        f"{'thumb_func' if f['thumb'] else 'arm_func'} 0x{f['addr']:X} {f['name']}\n" for f in functions), encoding="utf-8")
    build = {
        "title": proj["name"], "platform": "gba", "image": "baserom.gba", "output": "build/game.gba",
        "sha1": hashlib.sha1(image).hexdigest(), "base": BASE, "compiler": cfg["compiler"],
        "compiler_ranges": cfg.get("compiler_ranges") or [],
        "functions": functions, "symbols": dict(sorted(symbols.items(), key=lambda kv: kv[1])),
    }
    (out / "build.json").write_text(json.dumps(build, indent=1), encoding="utf-8")
    shutil.copyfile(Path(__file__).with_name("export_build.py"), out / "build.py")
    shutil.copyfile(work / cfg["rom"]["file"], out / "baserom.gba")
    matched = sum(1 for f in functions if f.get("c"))
    _docs(out, proj["name"], matched, len(functions), fallback)
    (out / ".gitignore").write_text("build/\nbaserom*\nasm/\n", encoding="utf-8")

    log("building the exported project to check it rebuilds the game byte for byte")
    proc = subprocess.run(capped([sys.executable, "build.py"]), cwd=out, capture_output=True, text=True, timeout=3600,
                          encoding="utf-8", errors="replace")
    identical = proc.returncode == 0 and "identical" in proc.stdout
    if not identical:
        log((proc.stdout + proc.stderr)[-3000:])
    return {"path": str(out), "identical": identical, "matched": matched, "functions": len(functions),
            "fallback": fallback, "log": (proc.stdout + proc.stderr)[-3000:]}


def _check_c(net, proj, row, thumb: bool, units, syms) -> tuple[str | None, str | None]:
    """(source to export, why it can't be C) for a matched function, trimming extra definitions from old batches."""
    source = row["matched_source"]
    if row["vram"] % 4:
        return None, "it starts halfway a word, where agbcc never puts a function"
    hdr = net._context(proj["id"], net._effective_unit(row, units))["header"]
    if re.search(r"\bstatic\b[^;{]*\b" + re.escape(row["name"]) + r"\s*\(", source or ""):
        return None, "a static function: kept as assembly so its callers link to its Thumb symbol"
    compiled = net._compile(proj, hdr, source, row)
    if not compiled.ok:
        return None, "doesn't compile any more"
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
        return None, "defines other functions too"
    from io import BytesIO

    from elftools.elf.elffile import ELFFile

    symtab = ELFFile(BytesIO(compiled.obj)).get_section_by_name(".symtab")
    sym = next((s for s in symtab.iter_symbols() if s.name == row["name"]), None) if symtab else None
    if sym is not None and sym["st_info"]["bind"] == "STB_LOCAL":
        return None, "a static function: kept as assembly so its callers link to its Thumb symbol"
    linked = arm.link(compiled.obj, row["name"], arm.ArmTarget(row["name"], row["vram"], row["target"], thumb),
                      syms, net.reader(proj, row))
    if not linked.exact:
        return None, "no longer matches"
    own = {}
    for section, offsets in linked.placements.items():
        base = {addr - off for off, addr in offsets.items()}
        if len(base) != 1:
            return None, "its own data isn't laid out like the game's"
        own[section] = base.pop()
    if own:
        # The tree places a matched function's code at its address; its own literal pool/table would overlap the
        # assembly bytes the rest of the ROM keeps there. Keep such a function as assembly for now (B5).
        return None, "its own data (a literal pool or table) needs a section of its own"
    return source, None


def _docs(out: Path, title: str, matched: int, total: int, fallback) -> None:
    notes = "".join(f"\n- `{n}`: kept as assembly, {why}" for n, why in fallback)
    (out / "README.md").write_text(f"""# {title} (decompilation)

A matching decompilation of {title} for the Game Boy Advance, started with [decompdecomp](https://github.com/decompteam/decompdecomp).
{matched} of {total} functions are C that compiles to exactly the original code, with agbcc or the compiler
`build.json` gives a function or its address range (old_agbcc); the rest is still assembly.
`build.py` rebuilds the ROM from this tree and checks it against your original, byte for byte.

## Build

1. Put your own copy of the game here as `baserom.gba` (it is in `.gitignore`; never commit it).
2. `python build.py` (needs decompdecomp installed, for its compilers, luvdis and the Arm GNU toolchain).

The first build disassembles your copy with [luvdis](https://github.com/aarant/luvdis) into `asm/`, one file per
function, using the names in `functions.cfg`.

## Layout

| Path | What it is |
| :-- | :-- |
| `src/<function>.c` | Decompiled functions, one per file, each matching the original. |
| `asm/` | Assembly of everything else, made from your copy by the first build. |
| `include/common.h` | Types, structs and prototypes worked out so far. |
| `functions.cfg` | Every function's address and name (rename here, then delete `asm/` to regenerate). |
| `build.json`, `build.py` | What's where (and any function or address range's own compiler), and the build. `build/game.ld` puts every piece at its address. |

Keep going with any tool: write a function as `src/<name>.c`, run `python build.py check <name>`, then
`python build.py`. When it says *identical*, the ROM still matches. This is the base for ports and mods: once
everything is C, the game can be rebuilt, changed and moved to other platforms.

The game's code and data belong to their rights holder: keep this tree to yourself unless you have the right to
share it.{chr(10) + chr(10) + '## Notes' + notes if notes else ''}
""", encoding="utf-8")
    (out / "AGENTS.md").write_text("""# Working on this decompilation

- Goal: C that agbcc (or the compiler `build.json` gives the function or its address range) turns into exactly the
  original bytes. `python build.py` must end with "identical".
- Pick a function from `asm/`, write it as `src/<name>.c` (one function, `#include "common.h"` first), then
  `python build.py check <name>`: it compiles it, compares it with the original and records it in `build.json`.
- Shared types and prototypes go in `include/common.h`. Never edit `baserom.gba` or `asm/` to force a match.
""", encoding="utf-8")
