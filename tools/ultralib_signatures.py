"""Rebuild libultra from decompals/ultralib's public source and write the N64's built-in library signatures.

    git clone https://github.com/decompals/ultralib.git <dir> && git -C <dir> checkout <COMMIT below>
    uv run python tools/ultralib_signatures.py <dir> [--compare-db DECOMP_HOME/.decomp/decomp.db]

Without the user's own SDK, library detection had nothing to compare a game's functions with: a PC with no N64 SDK
indexed found 2 library functions in a racing game where one with six SDK folders found 152, and the port's
WebAssembly build then compiled libultra's own C. ultralib rebuilds Nintendo's archives byte for byte from public C
and assembly, so the fingerprints of its objects are the SDK's, made without it. This builds each version and archive
ultralib vouches for (its README's table) with the app's own pinned compilers (gcc-2.7.2-kmc: decompals'
GCC 2.7.2 and binutils 2.6, ido-5.3: the IDO 5.3 recompilation, the ones ultralib's tools/Makefile fetches), keeps
the objects each archive holds (base/<version>/<archive>.txt) and writes every function's fingerprint (twins._key:
masked code and relocation layout, a SHA-1), size, name and the builds it came from. No code is written: the table is
hashes and names, like the GameCube's decomp-toolkit corpus.

--compare-db reads (read only) the signatures a decompdecomp home indexed from the original archives (Settings, SDK
folders, labelled `libultra 2.0X / <archive>.a`) and reports how many of their functions the rebuild reproduces.
"""

from __future__ import annotations

import argparse
import os
import sqlite3
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

from decompnet import toolchains
from decompnet.app.sdk_assembly import entries, object_prints
from decompnet.app.twins import ACROSS_MIN_BYTES
from decompnet.rom import match
from decompnet.rom.relocs import section_target
from elftools.elf.elffile import ELFFile
import io
import tomllib

COMMIT = "e24c836796df4bf520ff8b11a5c9d2cea3a66cbd"
VERSIONS = ("I", "J", "K", "L")
# ultralib's README: every archive of 2.0I-2.0L builds but IDO's libultra_d
ARCHIVES = ("libultra", "libultra_rom", "libgultra", "libgultra_d", "libgultra_rom")
OUT = Path(__file__).resolve().parent.parent / "src" / "decompnet" / "consoles" / "n64" / "ultralib_signatures.tsv"
RELOCS_OUT = Path(__file__).resolve().parent.parent / "src" / "decompnet" / "consoles" / "n64" / "ultralib_global_relocs.tsv"
GLOBALS_TOML = Path(__file__).resolve().parent.parent / "src" / "decompnet" / "consoles" / "n64" / "sdk_globals.toml"


def _catalog_global_names() -> set[str]:
    if not GLOBALS_TOML.is_file():
        return set()
    data = tomllib.loads(GLOBALS_TOML.read_text(encoding="utf-8"))
    names = set((data.get("globals") or {}).keys())
    for item in data.get("fixed") or []:
        names.add(str(item["name"]))
    return names


def _object_global_relocs(obj_bytes: bytes, catalog_names: set[str]) -> dict[tuple[str, int], set[tuple[int, int, str]]]:
    """Extract {(fingerprint, size): {(reloc_index, addend, symbol_name)}} for external globals in `catalog_names`."""
    out: dict[tuple[str, int], set[tuple[int, int, str]]] = defaultdict(set)
    if not catalog_names:
        return out
    prints = object_prints(obj_bytes)
    elf = ELFFile(io.BytesIO(obj_bytes))
    fn_entries = entries(elf)
    for name, p in prints.items():
        if p.size < ACROSS_MIN_BYTES or name not in fn_entries:
            continue
        shndx, start, size = fn_entries[name]
        code = elf.get_section(shndx).data()[start:start + size]
        raw = match.raw_relocs(elf, shndx, start, size, code)
        for i, r in enumerate(raw):
            sym = r["symtab"].get_symbol(r["symidx"])
            if sym["st_shndx"] != "SHN_UNDEF" or sym.name not in catalog_names:
                continue
            addend = section_target("mips", raw, i)
            if addend is not None:
                out[(p.key, p.size)].add((i, int(addend), sym.name))
    return out


def tools(checkout: Path) -> None:
    """ultralib's tools/gcc and tools/ido, as links to the app's pinned copies of the same compilers."""
    for folder, pack, extra in (("gcc", "gcc-2.7.2-kmc", {"strip-2.7": "strip"}), ("ido", "ido-5.3", {})):
        source = Path(toolchains.ensure(pack, log=print))
        target = checkout / "tools" / folder
        target.mkdir(parents=True, exist_ok=True)
        for item in source.iterdir():
            link = target / item.name
            if not link.exists():
                link.symlink_to(item)
        for name, of in extra.items():
            if not (target / name).exists():
                (target / name).symlink_to(source / of)


def build(checkout: Path, version: str, archive: str, catalog_names: set[str] | None = None):
    """{function: (fingerprint, size)} and optional global relocation map for objects in `archive`."""
    # AR_OLD=true: the archive itself isn't needed, only its objects (and ultralib's IDO ar wants binutils)
    done = subprocess.run(["make", "-k", f"-j{os.cpu_count() or 4}", "COMPARE=0", f"VERSION={version}",
                           f"TARGET={archive}", "AR_OLD=true"], cwd=checkout, capture_output=True, text=True)
    # by name in any case, as ultralib's Makefile finds them (`find -iname`): IDO's lists name drvrNew.o, the file
    # is drvrnew.o
    members = {m.lower() for m in (checkout / "base" / version / f"{archive}.txt").read_text().split()}
    found: dict[str, tuple[str, int]] = {}
    global_relocs: dict[tuple[str, int], set[tuple[int, int, str]]] = defaultdict(set)
    built = set()
    for obj in sorted((checkout / "build" / version / archive).rglob("*.o")):
        if obj.name.lower() not in members:
            continue
        built.add(obj.name.lower())
        raw = obj.read_bytes()
        for name, p in object_prints(raw).items():
            if p.size >= ACROSS_MIN_BYTES:
                found[name] = (p.key, p.size)
        if catalog_names:
            for key, specs in _object_global_relocs(raw, catalog_names).items():
                global_relocs[key].update(specs)
    if missing := sorted(members - built):
        print(f"  2.0{version} {archive}: {len(missing)} of {len(members)} objects didn't build: {missing[:8]}"
              + (f"\n{done.stderr[-1500:]}" if done.returncode else ""))
    return found, global_relocs


def compare(db: Path, version: str, archive: str, found: dict) -> str:
    conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    rows = conn.execute("SELECT name, fingerprint, size FROM sdk_signatures WHERE lower(corpus) LIKE ?",
                        (f"libultra 2.0{version.lower()} / {archive}.a /%",)).fetchall()
    if not rows:
        return "no original indexed"
    same = sum(found.get(n) == (k, s) for n, k, s in rows)
    differ = sorted(n for n, k, s in rows if n in found and found[n] != (k, s))
    return f"{same} of {len(rows)} original functions reproduced" + (f"; differ: {', '.join(differ[:6])}" if differ else "")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("ultralib", type=Path, help=f"a clone of decompals/ultralib at {COMMIT}")
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument("--global-relocs-out", type=Path, default=RELOCS_OUT)
    parser.add_argument("--compare-db", type=Path, help="a decompdecomp home's .decomp/decomp.db (read only)")
    args = parser.parse_args()
    checkout = args.ultralib.resolve()
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=checkout, capture_output=True, text=True).stdout.strip()
    if head != COMMIT:
        sys.exit(f"{checkout} is at {head or 'no commit'}: check out {COMMIT}, the commit this table pins")
    tools(checkout)
    catalog_names = _catalog_global_names()
    rows: dict[tuple[str, int, str], list[str]] = defaultdict(list)
    reloc_rows: dict[tuple[str, int], set[tuple[int, int, str]]] = defaultdict(set)
    for version in VERSIONS:
        for archive in ARCHIVES:
            found, grelocs = build(checkout, version, archive, catalog_names)
            note = compare(args.compare_db, version, archive, found) if args.compare_db else ""
            print(f"2.0{version} {archive}: {len(found)} functions" + (f" ({note})" if note else ""))
            for name, (key, size) in found.items():
                rows[key, size, name].append(f"2.0{version}/{archive}")
            for key, specs in grelocs.items():
                reloc_rows[key].update(specs)
    lines = [f"# decompals/ultralib {COMMIT}, rebuilt by tools/ultralib_signatures.py with the app's pinned compilers",
             "# fingerprint\tsize\tname\tbuilds"]
    lines += [f"{key}\t{size}\t{name}\t{','.join(builds)}" for (key, size, name), builds in sorted(rows.items())]
    args.out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"{len(rows)} signatures ({len({k for k, _, _ in rows})} distinct fingerprints) written to {args.out}")
    if reloc_rows:
        rlines = [
            f"# decompals/ultralib {COMMIT} external SDK global relocations (filtered by sdk_globals.toml)",
            "# fingerprint\tsize\treloc_index\taddend\tsymbol_name",
        ]
        for (fp, size), specs in sorted(reloc_rows.items()):
            for idx, addend, sym_name in sorted(specs):
                rlines.append(f"{fp}\t{size}\t{idx}\t{addend}\t{sym_name}")
        args.global_relocs_out.write_text("\n".join(rlines) + "\n", encoding="utf-8")
        print(f"{len(rlines) - 2} global relocation entries written to {args.global_relocs_out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
