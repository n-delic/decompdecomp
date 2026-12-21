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
from pathlib import Path

import yaml
from elftools.elf.elffile import ELFFile

from .. import toolchains
from ..candidate_work import elf as candidate_elf
from ..hostenv import console_python
from ..project import compiler_for
from ..readme_links import DECOMPDECOMP, START_YOUR_OWN
from . import export_workers, split
from .generated_cleanup import clear_generated as _clear_generated
from .symbols import AUTO_NAME

_ADDR_COMMENT = re.compile(r"/\*\s*([0-9A-F]+)\s+([0-9A-F]{8})\b")
_BSS_COMMENT = re.compile(r"/\*\s*([0-9A-F]{8})\s*\*/\s*\.space")
_DEFINES = re.compile(r"^\s*(?:glabel|dlabel|jlabel|alabel|ehlabel)\s+(\w+)|^\s*\.globl\s+(\w+)|^\s*(\w+):", re.M)
DISCARD = ["*(.reginfo)", "*(.MIPS.abiflags)", "*(.MIPS.options)", "*(.pdr)", "*(.comment)", "*(.mdebug*)",
           "*(.gnu.attributes)", "*(.note*)", "*(.gptab.*)"]


def _link_export(console, obj, name, target, symbols, reader):
    """A rebuild needs per-entry call bindings, which the native fast judge does not return."""
    from . import match

    if type(target) is not match.RomTarget:
        return console.link_function(obj, name, target, symbols, reader)
    token = match.rom_linker.set(None)
    try:
        return match.link(obj, name, target, symbols, reader)
    finally:
        match.rom_linker.reset(token)


def _needs_entry_only(linked, problem, single, donor_unit):
    """Keep per-function inferred call bindings out of the global linker namespace."""
    return bool(problem or not single or donor_unit or linked.inferred_library_calls)


def _shared_delay_spec(row, image, positions, console):
    """A return's delay slot can also be the next function's entry."""
    if console.arch != 'mips':
        return None
    offset, address, size = row['rom_offset'], row['vram'], row['size']
    code = row['target'] or b''
    if (not isinstance(offset, int) or not isinstance(address, int) or not isinstance(size, int)
            or offset < 0 or size < 12 or size % 4 or len(code) != size
            or image[offset:offset + size] != code
            or (address + size - 4, offset + size - 4) not in positions
            or int.from_bytes(code[-8:-4], 'big' if console.big_endian else 'little') != 0x03e00008):
        return None
    return {'size': size, 'relocs': json.loads(row['relocs'] or '[]')}


def _mark_shared_delays(functions, rows, image, console):
    """Keep overlap metadata even for assembly entries that may be matched later."""
    positions = {(f['vram'], f['rom']) for f in functions}
    for fn in functions:
        row = rows.get((fn['vram'], fn['rom']))
        if row and (shared := _shared_delay_spec(row, image, positions, console)):
            fn['shared_delay'] = shared


def _entry_reads_available(reads, image, segments, mappings):
    """Only extract entries whose judge reads the standalone image can reproduce."""
    ranges = [dict(rom_start=s['start'], rom_end=s['end'] or len(image), vram=s['vram'])
              for s in segments if s.get('type') == 'code'] + list(mappings)
    for addr, size, expected in reads:
        offsets = {s['rom_start'] + addr - s['vram'] for s in ranges
                   if 0 <= s['rom_start'] < s['rom_end'] <= len(image)
                   and s['vram'] <= addr and addr + size <= s['vram'] + s['rom_end'] - s['rom_start']}
        if len(offsets) != 1 or image[next(iter(offsets)):next(iter(offsets)) + size] != expected:
            return False
    return True


def _auto_addresses(texts, defined, segments=()) -> dict[str, int]:
    """The automatic names (func_8C000000, D_800A1234) these sources use that nothing defines, each at the address
    its name carries, so the standalone link can resolve them. `segments`: the split's segment names, any of which
    can follow the address (D_80120578_packed_overlay_EE2870)."""
    found = {}
    scope = "|".join(["_code_[0-9A-Fa-f]{8}(?:_[0-9A-Fa-f]+)?", *("_" + re.escape(name) for name in segments)])
    names = re.compile(rf"\b[A-Za-z]\w*_[0-9A-Fa-f]{{1,8}}(?:{scope}|_)?\b")
    suffix = re.compile(rf"(?:{scope})$")
    for text in texts:
        for word in set(names.findall(text)):
            # Inferred overlay scopes append their segment name after the
            # address; the suffix names a scope, not a second address.
            base = suffix.sub('', word).removesuffix('_')
            if (m := AUTO_NAME.fullmatch(base)) and word not in defined:
                found.setdefault(word, int(m.group(1), 16))
    return found


class ExportError(RuntimeError):
    pass


CONTEXT_INCLUDE = re.compile(r'^[ \t]*#[ \t]*include[ \t]*"context\.h"', re.M)


def exported_source(prelude: str, include: str, source: str) -> str:
    """A matched function's file in the export: its header first, as the judge compiled it. The judge offers the
    shared header as context.h, and some agents include it themselves: the export's header has the project's own
    name (common.h), so their #include "context.h" names that instead (#4: Champions of Norrath's export stopped
    at "context.h: No such file or directory"). Including it twice is what the judge compiled too."""
    return f'{prelude}#include "{include}"\n\n{CONTEXT_INCLUDE.sub(f"#include \"{include}\"", source.strip())}\n'


_SPLAT_LABEL = re.compile(
    r'^[ \t]*(nonmatching|glabel|dlabel|jlabel|alabel|ehlabel|enddlabel)[ \t]+'
    r'([A-Za-z_.$][\w.$]*)(?=[, \t\r\n]|$)[^\n]*(?:\n|$)', re.M)
_SPLAT_CODE_LABEL = re.compile(
    r'^[ \t]*(nonmatching|glabel|dlabel|jlabel|alabel|ehlabel|enddlabel|endlabel)[ \t]+'
    r'([A-Za-z_.$][\w.$]*)(?=[, \t\r\n]|$)[^\n]*(?:\n|$)', re.M)


def _starts_with_data_label(text: str, name: str) -> bool:
    """Splat can put a raw data block in its nonmatchings directory."""
    label = next(((kind, found) for kind, found in _SPLAT_LABEL.findall(text)
                  if kind in ('glabel', 'jlabel', 'dlabel')), None)
    return label == ('dlabel', name)


def remove_foreign_bank_labels(root: Path, functions, segments=()) -> None:
    """Keep named entries and scoped local labels only in their original ROM bank."""
    locations = {row['name']: row['rom_offset'] for row in functions if row['rom_offset'] is not None}
    scopes = {}
    for segment in segments:
        if (segment.get('type') == 'code' and isinstance(segment.get('name'), str)
                and isinstance(segment.get('start'), int) and isinstance(segment.get('end'), int)
                and isinstance(segment.get('vram'), int)):
            scopes.setdefault(segment['name'], []).append(segment)
    for path in (root / 'asm' / 'nonmatchings').rglob('*.s'):
        text = path.read_text(encoding='utf-8')
        removed_entries = set()
        def keep(match, source=text, directory=path.parent.name, removed_entries=removed_entries):
            name = match[2]
            if match[1] == 'endlabel':
                if name in removed_entries:
                    removed_entries.remove(name)
                    return ''
                return match[0]
            expected = locations.get(name)
            if expected is None and (local := re.fullmatch(r'\.L([0-9A-Fa-f]{8})_(.+)', name)):
                address = int(local[1], 16)
                owners = [s for s in scopes.get(local[2], [])
                          if s['vram'] <= address < s['vram'] + s['end'] - s['start']]
                if len(owners) == 1:
                    expected = owners[0]['start'] + address - owners[0]['vram']
                elif not scopes and re.fullmatch(r'code_[0-9A-Fa-f]+', local[2]):
                    if not (directory == local[2] or directory.startswith(local[2] + '_')):
                        return ''
            if expected is None:
                return match[0]
            next_word = _ADDR_COMMENT.search(source, match.end())
            if next_word and int(next_word[1], 16) != expected:
                if match[1] == 'glabel':
                    removed_entries.add(name)
                return ''
            return match[0]
        updated = _SPLAT_CODE_LABEL.sub(keep, text)
        if updated != text:
            path.write_text(updated, encoding='utf-8')


def remove_shadowed_bss(root: Path, functions) -> None:
    """Splat may reuse loaded code addresses as data labels. Keep the bytes and the actual text definition."""
    bss = {}
    labels = set()
    for path in (root / 'asm' / 'data').rglob('*.s'):
        text = path.read_text(encoding='utf-8')
        bss[path] = text
        labels.update(name for directive, name in _SPLAT_LABEL.findall(text) if directive not in ('nonmatching', 'enddlabel'))
    if not labels:
        return
    text_names = {fn['name'] for fn in functions} & labels
    for path in (root / 'asm' / 'nonmatchings').rglob('*.s'):
        text_names.update(name for directive, name in _SPLAT_LABEL.findall(path.read_text(encoding='utf-8'))
                          if name in labels and directive not in ('nonmatching', 'enddlabel'))
    for path, text in bss.items():
        updated = _SPLAT_LABEL.sub(lambda hit: '' if hit[2] in text_names else hit[0], text)
        if updated != text:
            path.write_text(updated, encoding='utf-8')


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


def _resplit_unemitted(config, root, rows, image, excluded=()):
    """Give known non-overlapping entries swallowed by splat a new source unit."""
    paths = sorted((root/'asm'/'nonmatchings').glob('**/*.s'))
    present = {(vram, rom) for path in paths for rom, vram in [_first_address(path)] if vram is not None}
    eligible = {row['name']: row for row in rows if row['name'] not in excluded
                and (row['vram'], row['rom_offset']) not in present}
    mappings = _segments(config)
    changed = []
    for path in paths:
        # One cut per oversized output file is enough for the next splat pass
        # to expose the remaining entries; subsequent passes can cut again.
        text = path.read_text(encoding='utf-8', errors='replace')
        for kind, name in _SPLAT_LABEL.findall(text):
            if kind != 'alabel' or name not in eligible:
                continue
            row = eligible[name]
            lo, size, address, target = row['rom_offset'], row['size'], row['vram'], row['target']
            if (type(lo) is not int or type(size) is not int or type(address) is not int
                    or lo < 0 or size <= 0 or lo+size > len(image)
                    or not isinstance(target, bytes) or target != image[lo:lo+size]):
                continue
            if any(other['name'] != name and type(other['rom_offset']) is int and type(other['size']) is int
                   and other['rom_offset'] < lo < other['rom_offset']+other['size'] for other in rows):
                continue
            owners = [s for s in mappings if s.get('type') == 'code' and s.get('end') is not None
                      and s['start'] <= lo < lo+size <= s['end']
                      and s.get('vram') is not None and s['vram']+lo-s['start'] == address]
            if len(owners) != 1:
                continue
            segment = next((s for s in config['segments'] if isinstance(s, dict)
                            and s.get('type') == 'code' and s.get('start') == owners[0]['start']), None)
            if segment is None:
                continue
            subs = segment.get('subsegments', [])
            preceding = [s for s in subs if isinstance(s, list) and len(s) >= 3
                         and isinstance(s[0], int) and s[0] < lo]
            following = [s[0] for s in subs if isinstance(s, list) and s and isinstance(s[0], int) and s[0] >= lo]
            source = max(preceding, key=lambda s:s[0], default=None)
            if source is None or source[1] != 'c' or (following and min(following) <= lo):
                continue
            stem = str(source[2]).rsplit('/', 1)[-1][:120]
            directory = str(source[2]).rpartition('/')[0]
            new = f'{stem}_export_{lo:X}'
            if directory:
                new = f'{directory}/{new}'
            subs.append([lo, 'c', new])
            subs.sort(key=lambda s:s[0] if isinstance(s, list) and s and isinstance(s[0], int)
                      else s.get('start', float('inf')) if isinstance(s, dict) else float('inf'))
            changed.append(name)
            break
    return changed, present


def _symbol_lines(net, proj, rows=None, excluded=(), segments=(), unsized=()) -> list[str]:
    """symbol_addrs.txt entries for every function and every named symbol, so splat writes the project's names. A
    function's size too: spimdisasm ends a function with a switch at its first return, and the import put the cases
    back (split.merge_switch_cases: a PSP game's GCC and EE-GCC 3.2 load jump tables that way), so splat must too."""
    syms = net.symbols(proj["id"])
    if rows is None:
        rows = net.project_store(proj['id']).all("SELECT name, vram, size FROM functions WHERE project_id=?", proj["id"])
    funcs = {r["vram"] for r in rows}
    counts = {}
    for row in rows:
        counts[row["vram"]] = counts.get(row["vram"], 0) + 1
    lines = []
    for row in sorted(rows, key=lambda r: (r["vram"], dict(r).get("rom_offset") or -1)):
        vram = row["vram"]
        suffix = ""
        rom = dict(row).get("rom_offset")
        owner = next((s for s in segments if s.get("type") == "code" and s["start"] <= rom < s["end"]
                      and s["vram"] + rom - s["start"] == vram), None) if rom is not None else None
        if counts[vram] > 1 and (owner is None or not owner.get("exclusive_ram_id")):
            where = f" at ROM offset 0x{rom:X}" if isinstance(rom, int) else ""
            raise ExportError(f"Overlapping function {row['name']}{where} has no matching scoped ROM bank. "
                              "Review its ROM-to-memory mapping.")
        if owner is not None and owner.get("exclusive_ram_id"):
            suffix = f" rom:0x{rom:X} segment:{owner['name']}"
        size = "" if row["name"] in unsized else f" size:0x{row['size']:X}"
        lines.append(f"{row['name']} = 0x{vram:08X}; // type:func{size}{suffix}")
    # One name per address: splat refuses two ("Duplicate symbol detected", an N64 game whose agents gave one address
    # two names). The table's own name for the address labels it; the other names still link, from build.json.
    named = set(funcs)
    function_names = {row['name'] for row in rows}
    for s in sorted(syms.by_name.values(), key=lambda s: (s.address, s.name != syms.name_at(s.address)[0], s.name)):
        # A moved function can leave a symbol with the same name at its former address. Splat
        # cannot define one name twice; the function row is the current placement for that name.
        if s.name in excluded or s.name in function_names or s.address in named or AUTO_NAME.match(s.name):
            continue
        named.add(s.address)
        lines.append(f"{s.name} = 0x{s.address:08X};")
    return lines


def _fallthrough_entries(rows, console):
    """Let splat split a reviewed entry that falls directly into another entry."""
    starts = {(r['vram'], r['rom_offset']) for r in rows}
    return {r['name'] for r in rows if r['rom_offset'] is not None
            and (r['vram'] + r['size'], r['rom_offset'] + r['size']) in starts
            and console.boundary_reason(r['target'] or b'')}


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
        seg = dict(seg) | {"start": start, "end": end}
        # splat's parent size spans the address gap left by newly discovered code segments. Export only the
        # actual BSS extent, whose start may be well beyond this parent's shortened ROM-backed data.
        bss_vram = next((sub["vram"] for sub in seg.get("subsegments", [])
                         if isinstance(sub, dict) and sub.get("type") == "bss" and "vram" in sub), None)
        if bss_vram is not None and end is not None and "vram" in seg:
            seg["bss_size"] = seg["vram"] + end - start + int(seg.get("bss_size") or 0) - bss_vram
        out.append(seg)
    return out


def _analysis_only_names(cfg, rows):
    """Appended relocatable banks are rebuilt separately from the cartridge's splat split."""
    banks = cfg.get('donor_overlays') or {}
    native_end = min(banks.values(), default=None)
    return ({row['name'] for row in rows if row['rom_offset'] is not None and row['rom_offset'] >= native_end}
            if native_end is not None else set())


def _export_segments(config: dict, functions) -> dict:
    """Keep known function tails out of data when regenerating the export's split.

    An inferred text boundary can land on a return's delay slot. The importer
    already recovered that word in the function; exporting the old boundary
    would put it in both the compiled function and a data object.
    """
    from .reviewed import extend_config, restore_cut_banks, restore_matched_entries
    restored = []
    config = extend_config(restore_cut_banks(config, restored=restored), functions)
    # Rejoining a bank can hide open and set-aside entries as well as matches.
    # Keep every recorded body visible so staging can verify it and exports retain it.
    restore_matched_entries(config, functions, restored, only_matched=False)
    # Two recorded entries can share a return. Anchor the later entry before
    # removing interior cuts so both remain visible to the staged split.
    for bank in _segments(config):
        if bank.get('type') != 'code' or type(bank.get('vram')) is not int or bank.get('end') is None:
            continue
        rows = sorted((dict(f) for f in functions if type(dict(f).get('rom_offset')) is int
                       and type(dict(f).get('vram')) is int and type(dict(f).get('size')) is int
                       and bank['start'] <= f['rom_offset'] < f['rom_offset']+f['size'] <= bank['end']
                       and bank['vram'] + f['rom_offset']-bank['start'] == f['vram']),
                      key=lambda row: row['rom_offset'])
        shared, end = [], bank['start']
        for row in rows:
            if row['rom_offset'] < end:
                shared.append(row)
            end = max(end, row['rom_offset']+row['size'])
        if shared:
            restore_matched_entries(config, shared, [(bank['start'], bank['start'], bank['end'])], only_matched=False)
    starts = {(f['vram'], dict(f).get('rom_offset')) for f in functions}
    for segment in config.get('segments', []):
        if not isinstance(segment, dict) or segment.get('type') != 'code' or 'vram' not in segment:
            continue
        subs = segment.get('subsegments', [])
        kept = []
        for sub in subs:
            at = sub[0] if isinstance(sub, list) and sub else sub.get('start') if isinstance(sub, dict) else None
            kind = sub[1] if isinstance(sub, list) and len(sub) > 1 else sub.get('type') if isinstance(sub, dict) else None
            address = segment['vram']+at-segment['start'] if isinstance(at, int) else None
            inside_function = (kind == 'c' and address is not None and (address, at) not in starts
                               and any(f['vram'] is not None and type(dict(f).get('rom_offset')) is int
                                       and f['vram'] < address < f['vram']+f['size']
                                       and f['rom_offset']+address-f['vram'] == at for f in functions))
            if not inside_function:
                kept.append(sub)
        segment['subsegments'] = kept
    # The export writes its own complete symbol table; project-specific paths are not copied there.
    config.setdefault('options', {})['symbol_addrs_path'] = ['symbol_addrs.txt']
    # Splat uses the function sizes we supply to keep switch tails in text. Its BSS scan
    # also uses those sizes to insert padding, which can assert when a sized symbol
    # overlaps the end of a BSS subsection. Let the configured BSS boundaries size it.
    config.setdefault('options', {})['create_bss_pads'] = False
    for segment in _segments(config):
        if segment.get('type') != 'code' or 'vram' not in segment:
            continue
        subs = segment.get('subsegments', [])
        for index, sub in enumerate(subs):
            start = sub[0] if isinstance(sub, list) else sub.get('start')
            kind = sub[1] if isinstance(sub, list) else sub.get('type')
            if start is None or kind not in ('data', 'rodata', '.data', '.rodata'):
                continue
            address = segment['vram'] + start - segment['start']
            ends = [f['vram'] + f['size'] for f in functions
                    if f['vram'] is not None and f['vram'] < address < f['vram'] + f['size']
                    and (dict(f).get('rom_offset') is None or
                         f['rom_offset'] == segment['start'] + f['vram'] - segment['vram'])]
            if not ends:
                continue
            end = start + max(ends) - address
            following = [s[0] if isinstance(s, list) else s.get('start') for s in subs[index + 1:]]
            limit = next((offset for offset in following if offset is not None), segment['end'])
            if limit is None or end >= limit:
                raise ExportError('a known function overlaps a complete data segment; review its boundaries before exporting')
            if isinstance(sub, list):
                sub[0] = end
            else:
                sub['start'] = end
    return config


def _single_definition(obj: bytes, name: str) -> bool:
    """One exported object occupies one function's slot. Extra helper bodies can match in isolation but collide
    with their own slots in the full image; don't silently include those definitions twice."""
    from ..elfobj import _function_symbols, unmangle

    # Count before name mapping: overloads can map to the same game name, but still have
    # separate bodies. The ordinary judge resolves the single C++ method back to that name.
    if len(_function_symbols(candidate_elf(obj, ELFFile))) != 1:
        return False
    obj = unmangle(obj, lambda symbol: symbol == name)
    elf=candidate_elf(obj, ELFFile)
    if set(_function_symbols(elf))!={name}:return False
    # A debug-only static procedure has no linkable entry symbol. It needs the
    # same freshly judged matching-only extraction as a real multi-body unit.
    symtab=elf.get_section_by_name('.symtab')
    section,start,_=_function_symbols(elf)[name]
    return bool(symtab and any(s.name==name and s['st_info']['bind']=='STB_GLOBAL'
                              and s['st_shndx']==section and s['st_value']==start
                              for s in symtab.iter_symbols()))


def _section_bases(placements: dict) -> tuple[dict, str | None]:
    """Constants must share one judge-proven base. A standalone object's preferred section alignment need not
    match a constant pool inside the original translation unit; the build script preserves the verified base."""
    bases = {}
    for section, offsets in placements.items():
        possible = {address - offset for offset, address in offsets.items()}
        if len(possible) != 1:
            return {}, "its own data isn't laid out like the game's"
        bases[section] = possible.pop()
    return bases, None


def _plain_datum(obj: bytes, name: str, size: int) -> bool:
    """The object holds the datum and nothing else (zero padding aside): no strings or statics of its own, which
    would land after it in the game's data instead of where the game keeps them."""
    from elftools.elf.elffile import ELFFile

    elf = candidate_elf(obj, ELFFile)
    symtab = elf.get_section_by_name(".symtab")
    sym = next((s for s in (symtab.iter_symbols() if symtab else ()) if s.name == name
                and isinstance(s["st_shndx"], int)), None)
    if sym is None or sym["st_value"] != 0:
        return False
    for section in elf.iter_sections():
        if section.name not in (".data", ".rodata", ".sdata", ".rdata") or section["sh_type"] == "SHT_NOBITS":
            continue
        content = section.data()
        rest = content[size:] if elf.get_section_index(section.name) == sym["st_shndx"] else content
        if rest.strip(b"\0"):
            return False
    return True


def _data_in_c(net, proj, out: Path, layout: list, objects: list, image: bytes, cfg: dict, log) -> list[dict]:
    """The game's data from its C (app/data_units.py): the raw segment that holds a region of initialised data
    becomes a segment placed at its address, each matched datum compiled and judged again at its own; the build
    assembles every other byte of it from the user's copy (fill_gaps), and its whole-image check proves the C."""
    from ..app import data_units
    from .data_match import link_data

    regions = data_units.initialised_data(net, proj)
    units = {a: u for a, u in data_units.matched(net, proj).items()}
    if not regions or not units:
        return []
    rows = {r["address"]: r for r in data_units._store(net, proj).all(
        "SELECT address, source FROM data_units WHERE project_id=? AND status='matched'", proj["id"])}
    symbols = net.symbols(proj["id"])
    context = net._context(proj["id"])
    header = context["header"] if context is not None else ""
    placed, kept_out = [], []
    for region in regions:
        lo, hi = region["vram"], region["vram"] + region["size"]
        at = next((i for i, seg in enumerate(layout) if seg["kind"] == "raw" and seg["start"] == region["rom_start"]),
                  None)
        if at is None:
            log(f"the data at 0x{lo:08X} isn't a raw segment of the split: its C stays out of the export for now")
            continue
        raw = layout[at]
        following = [seg["start"] for seg in layout if seg["start"] > raw["start"]]
        raw_end = min(following, default=len(image))
        end = region["rom_start"] + region["size"]
        if raw_end < end:
            log(f"the data at 0x{lo:08X} runs past its raw segment: its C stays out of the export for now")
            continue
        pieces = []
        for address in sorted(a for a in units if lo <= a < hi):
            name = symbols.name_at(address)[0]
            source = rows[address]["source"]
            identity = {"id": None, "name": name, "vram": address, "meta": "{}", "target": None, "relocs": None}
            compiled = net._compile(proj, header, source, identity)
            if not compiled.ok:
                kept_out.append((name, "doesn't compile any more"))
                continue
            judged = link_data(compiled.obj, name, symbols, data_units.reader(net, proj),
                               big_endian=bool(cfg.get("big_endian", True)), native=net.console(proj).rust_desktop_judge)
            if not judged.exact or not judged.initialised:
                kept_out.append((name, "no longer holds the game's bytes"))
                continue
            if not _plain_datum(compiled.obj, name, judged.size):
                kept_out.append((name, "its C brings strings or statics of its own"))
                continue
            src = out / "src" / "data" / f"{name}.c"
            src.parent.mkdir(parents=True, exist_ok=True)
            prelude = toolchains.source_prelude(toolchains.get(compiler_for(cfg, address, identity)["toolchain"]),
                                                source + "\n" + header)
            src.write_text(exported_source(prelude, "common.h", source), encoding="utf-8")
            obj = f"build/src/data/{name}.o"
            pieces.append({"vram": address, "obj": obj})
            placed.append({"name": name, "src": src.relative_to(out).as_posix(), "obj": obj, "vram": address,
                           "size": judged.size})
        if not pieces:
            continue
        segment = {"name": raw["name"], "kind": "code", "start": region["rom_start"], "end": end, "vram": lo,
                   "bss_vram": None, "bss_size": 0, "pieces": pieces, "bss": [],
                   "subalign": 1}  # each datum exactly at its address: a 2-byte one may start at ...42
        if raw_end > end:  # the rest of the raw segment stays raw, from its own slice of the image
            rest = f"{raw['name']}_rest"
            blob = out / "assets" / f"{rest}.bin"
            blob.parent.mkdir(exist_ok=True)
            blob.write_bytes(image[end:raw_end])
            stub, obj = f"asm/bin/{rest}.s", f"build/asm/bin/{rest}.o"
            objects.append({"kind": "asm", "src": stub, "obj": obj})
            layout.insert(at + 1, {"name": rest, "kind": "raw", "start": end, "objects": [obj], "stub": stub,
                                   "incbin": f"assets/{rest}.bin"})
        objects[:] = [o for o in objects if o["obj"] not in raw["objects"]]
        layout[at] = segment
    for name, why in kept_out[:20]:
        log(f"data {name}: from the game's bytes, not its C ({why})")
    if placed:
        log(f"{len(placed)} data units built from their C")
    return placed


def _export_headers(net, project_id, units):
    """An interrupted import can leave a unit without a saved header."""
    return {unit: context['header'] if context is not None else ''
            for unit, context in net._contexts(project_id, {*units, ''}).items()}


def export_rom(net, slug: str, out: Path, console, log=print, *, sources=None) -> dict:
    """Write the rebuildable tree to `out`, build it once and report: {"path", "identical", "matched", ...}.
    `console` (consoles/) says its processor's assembler flags, the image's extension, its assembly's preamble."""
    from ..consoles import EXPORT

    proj = net._project(slug)
    cfg = net.cfg(proj)
    store = net.project_store(proj['id'])
    population = store.all('SELECT name,vram,size,rom_offset,meta,target,status FROM functions WHERE project_id=?', proj['id'])
    analysis_only = _analysis_only_names(cfg, population)
    excluded = analysis_only | {r['name'] for r in population if r['meta'] and console.overlay_cartridge_placement(r, cfg)}
    # Raw overlay entries still occupy space in the cartridge split; build their C
    # through the loader path while the assembly supplies the original placeholders.
    population = [row for row in population if row['name'] not in analysis_only]
    if EXPORT not in console.features:
        raise ExportError(f"exporting a rebuildable project isn't supported for {console.name or 'this console'} yet")
    work = Path(proj["root"])
    configs = sorted(work.glob("*.yaml"))
    if not configs:
        raise ExportError("this project has no splat configuration to export from")
    image_name = cfg["rom"].get("donor_analysis_base", cfg["rom"]["file"])
    image = (work / image_name).read_bytes()

    if out.exists():
        keep = {".git"}
        for child in out.iterdir():
            if child.name not in keep:
                shutil.rmtree(child) if child.is_dir() else child.unlink()
    out.mkdir(parents=True, exist_ok=True)

    # 1. splat again, with the project's names
    from .export_process import progress_step, run
    from .export_process import verify as verify_build

    progress_step(log, 1, "Extracting assembly and data")
    log("writing the assembly with the project's names (splat)")
    split_config = yaml.safe_load(configs[0].read_text(encoding='utf-8'))
    known = population
    exported_config = _export_segments(split_config, known)
    (out / 'splat.yaml').write_text(yaml.safe_dump(exported_config, sort_keys=False), encoding='utf-8')
    shutil.copyfile(work / image_name, out / image_name)
    for extra in ("reloc_addrs.txt",):
        if (work / extra).exists():
            shutil.copyfile(work / extra, out / extra)
    # A sized fallthrough entry can make splat absorb all following entries into
    # its assembly file. Leave its extent to splat when another entry begins
    # exactly at its end; boundary review still decides whether it is valid.
    unsized = _fallthrough_entries(population, console)
    (out / "symbol_addrs.txt").write_text("\n".join(_symbol_lines(net, proj, population, analysis_only, _segments(exported_config), unsized)) + "\n", encoding="utf-8")
    while True:
        res = run([console_python(), "-m", "splat", "split", "splat.yaml"], out, log)
        if res.returncode != 0:
            raise ExportError("splat failed:\n" + (res.stdout + res.stderr)[-1500:])
        cuts, present = _resplit_unemitted(exported_config, out, population, image, excluded)
        if not cuts:
            missing = [r['name'] for r in population if r['name'] not in excluded and r['status'] == 'matched'
                       and (r['vram'], r['rom_offset']) not in present]
            if missing:
                raise ExportError(f"Splat did not emit {len(missing)} matched functions, including {missing[0]}. "
                                  "Review their boundaries before exporting.")
            break
        log(f"Splitting {len(cuts)} known entries that splat placed inside other functions.")
        (out/'splat.yaml').write_text(yaml.safe_dump(exported_config, sort_keys=False), encoding='utf-8')
        for folder in (out/'asm', out/'src'):
            if folder.is_dir():
                _clear_generated(folder, log)
    remove_foreign_bank_labels(out, population, _segments(exported_config))
    for generated in (out / "src").glob("*.c"):
        generated.unlink()  # splat's INCLUDE_ASM files: this tree builds one object per function instead
    for ld in out.glob("*.ld"):
        ld.rename(out / f"splat-{ld.name}")

    # 2. which function is where, and which are matched
    rows = {(r["vram"], r["rom_offset"]): r for r in net.project_store(proj['id']).all("SELECT * FROM functions WHERE project_id=?", proj["id"])
            if r["name"] not in excluded}
    sources = sources or {}
    rows = {address: dict(row) | ({"matched_source": sources[row['id']]['source'], "status": "matched"}
                                if row['id'] in sources else {}) for address, row in rows.items()}
    units = net._unit_contexts(proj["id"])
    headers = _export_headers(net, proj["id"], units)
    header = headers[""]
    (out / "include").mkdir(exist_ok=True)
    (out / "include" / "common.h").write_text(header, encoding="utf-8")
    for u in units:
        (out / "include" / f"common_{u}.h").write_text(headers[u], encoding="utf-8")
    for path in (out / "asm").glob("**/*.s"):  # what GNU as can't read as spimdisasm writes it, as raw words
        text = path.read_text(encoding="utf-8")
        if (raw := console.export_asm(text)) != text:
            path.write_text(raw, encoding="utf-8")
    functions, data_blocks = [], []
    for path in sorted((out / "asm" / "nonmatchings").glob("**/*.s")):
        rom_off, vram = _first_address(path)
        if vram is None:
            continue
        if ((vram, rom_off) not in rows
                and _starts_with_data_label(path.read_text(encoding='utf-8'), path.stem)):
            data_blocks.append(path)
            continue
        functions.append({"name": path.stem, "seg": path.parent.name, "vram": vram, "rom": rom_off,
                          "asm": path.relative_to(out).as_posix()})
    functions.sort(key=lambda f: f["vram"])

    from ..app.function_names import canonical_source

    matched_rows = {address: row for address, row in rows.items()
                    if row["status"] == "matched" and row["matched_source"]}

    def compile_match(row):
        row = dict(row) | {"matched_source": canonical_source(row, row["matched_source"])}
        unit = net._effective_unit(row, units)
        hdr = headers[unit]
        try:
            return row, unit, hdr, net._compile(proj, hdr, row["matched_source"], row), None
        except toolchains.ToolchainError as error:
            return row, unit, hdr, None, error

    entry_segments = _segments(_export_segments(split_config, known))
    entry_mappings = cfg.get("audit_data_mappings") or []
    _mark_shared_delays(functions, rows, image, console)
    objects, private, as_fallback = [], [], []
    check = getattr(log, 'check_cancel', lambda: None)
    candidates = (matched_rows[(f["vram"], f["rom"])] for f in functions if (f["vram"], f["rom"]) in matched_rows)
    with export_workers.ordered(compile_match, candidates, check) as results:
        for index, f in enumerate(functions):
            check()
            progress_step(log, 2, 'Checking exported functions', done=index, total=len(functions), function=f['name'])
            f["obj_asm"] = f"build/{Path(f['asm']).with_suffix('.o').as_posix()}"
            if (f["vram"], f["rom"]) not in matched_rows:
                f["kind"] = "asm"
                continue
            row, unit, hdr, compiled, error = next(results)
            if error is not None:
                # Keep assembly when an optional compiler is unavailable.
                as_fallback.append((f["name"], f"compiler unavailable: {error}"))
                f["kind"] = "asm"
                continue
            if not compiled.ok:
                as_fallback.append((f["name"], "doesn't compile any more"))
                f["kind"] = "asm"
                continue
            from ..app.donor_unit import is_unit
            donor_unit = is_unit(hdr, proj)
            single = _single_definition(compiled.obj, row["name"])
            reader = net.reader(proj, row)
            linked = _link_export(console, compiled.obj, row["name"], net._rom_target(row),
                                  net.symbols(proj["id"]), reader)
            if not linked.exact:
                as_fallback.append((f["name"], "no longer matches"))
                f["kind"] = "asm"
                continue
            bases, problem = _section_bases(linked.placements)
            shared_delay = f.get('shared_delay')
            if _needs_entry_only(linked, problem, single, donor_unit) or shared_delay:
                # Calls inferred from one target cannot be global symbols: another bank
                # can bind the same compiler helper name to a different address.
                # Recompile and judge this entry every build; the builder can retain
                # scattered original pools and other function bodies without placing them in this entry's slot.
                if not _entry_reads_available(linked.required_data_reads, image, entry_segments, entry_mappings):
                    as_fallback.append((f['name'], 'its constant data cannot be verified in the exported image'))
                    f['kind'] = 'asm'
                    continue
                from .export_entry import object_for
                try:object_for(compiled.obj,row['name'],linked.linked_code)
                except (ValueError,TypeError) as error:
                    as_fallback.append((f['name'],problem or str(error)));f['kind']='asm';continue
                f['entry_only']=True
                if shared_delay:
                    f['shared_delay'] = shared_delay
                bases={}
            # the folder a person or polishing agent filed it in (app/source_folders.py), else its segment's
            folder = row.get("source_folder") or f["seg"]
            src = out / "src" / folder / f"{f['name']}.{'cpp' if compiled.language == 'c++' else 'c'}"  # as it compiled
            src.parent.mkdir(parents=True, exist_ok=True)
            include = "common.h" if not unit else f"common_{unit}.h"
            prelude = toolchains.source_prelude(toolchains.get(compiler_for(cfg, row["vram"], row)["toolchain"]), row["matched_source"]+"\n"+hdr)
            src.write_text(exported_source(prelude, include, row["matched_source"]), encoding="utf-8")
            f["kind"] = "c"
            f["src"] = src.relative_to(out).as_posix()
            f["obj"] = f"build/src/{folder}/{f['name']}.o"
            private += [(f["obj"], section, base) for section, base in bases.items()]

    overlays = []
    all_rows = store.all('SELECT * FROM functions WHERE project_id=? ORDER BY rom_offset', proj['id']) if excluded else ()
    overlay_rows = (dict(row) | ({'matched_source': sources[row['id']]['source'], 'status': 'matched'}
                                 if row['id'] in sources else {})
                    for row in all_rows if row['name'] in excluded)
    overlay_rows = [row for row in overlay_rows if row['status'] == 'matched' and row['matched_source']]
    with export_workers.ordered(compile_match, overlay_rows, check) as results:
        for row, unit, hdr, compiled, error in results:
            check()
            target = net._rom_target(row)
            placement = console.export_overlay(target)
            if placement is None:
                as_fallback.append((row['name'], 'Overlay placement needs a supported relocation table. Reimport the ROM.'))
                continue
            if error is not None or not compiled.ok:
                as_fallback.append((row['name'], f'overlay C could not be compiled: {error or 'compilation failed'}'))
                continue
            linked = console.link_function(compiled.obj, row['name'], target, net.symbols(proj['id']), net.reader(proj, row))
            if not linked.exact:
                as_fallback.append((row['name'], 'overlay C no longer matches its bytes and relocation bindings'))
                continue
            src = out / 'src' / f"uso_{placement['section']:X}" / f"{row['name']}.{'cpp' if compiled.language == 'c++' else 'c'}"
            src.parent.mkdir(parents=True, exist_ok=True)
            compiler = compiler_for(cfg, row['vram'], row)
            prelude = toolchains.source_prelude(toolchains.get(compiler['toolchain']), row['matched_source'] + "\n" + hdr)
            include = f'common_{unit}.h' if unit else 'common.h'
            src.write_text(exported_source(prelude, include, row['matched_source']), encoding='utf-8')
            overlays.append({'name': row['name'], 'c': src.relative_to(out).as_posix(),
                             'compiler': compiler, 'placement': placement})
    if excluded:
        log(f'Rebuilding {len(overlays)} overlay functions from C. '
            f'The other {len(excluded) - len(overlays)} retain their original cartridge text.')

    progress_step(log, 3, 'Writing data and layout')

    # 3. everything else splat wrote: entry code, data, bss, binary blobs
    config = yaml.safe_load((out / "splat.yaml").read_text(encoding="utf-8"))
    segments = _segments(config)
    pieces = []  # (segment name, vram or None, rom offset or None, object, sections)
    for path in sorted((out / "asm").glob("*.s")) + sorted((out / "asm" / "data").glob("**/*.s")) + data_blocks:
        rom_off, vram = _first_address(path)
        obj = f"build/{path.relative_to(out).with_suffix('.o').as_posix()}"
        entry = {"kind": "asm", "src": path.relative_to(out).as_posix(), "obj": obj}
        if path in data_blocks:
            entry['wrap'] = True  # splat's nonmatching data still uses the function macro preamble
        objects.append(entry)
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
    asm_texts = []
    for path in (out / "asm").glob("**/*.s"):
        asm_texts.append(path.read_text(errors="replace", encoding="utf-8"))
        defined.update(next(x for x in m.groups() if x) for m in _DEFINES.finditer(asm_texts[-1]))
    defined.update(f["name"] for f in functions)
    layout = []
    for seg in segments:
        kind = seg.get("type")
        name = re.sub(r"\W", "_", str(seg.get("name") or f"{seg['start']:X}"))
        if name[0].isdigit():
            name = "seg_" + name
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
    data_c = _data_in_c(net, proj, out, layout, objects, image, cfg, log)
    defined.update(d["name"] for d in data_c)
    syms = net.symbols(proj["id"])
    absolute = {s.name: s.address for s in syms.by_name.values() if s.name not in defined and s.name not in analysis_only}
    # Startup assembly can retain an import-time alias after a discovered function receives an address-based
    # name. Keep those known addresses too; otherwise its named jump target is undefined in the standalone link.
    for name, address in split.named_symbols(work).items():
        if name not in defined:
            absolute.setdefault(name, address)
    for auto in ("undefined_syms_auto.txt", "undefined_funcs_auto.txt"):
        p = out / auto
        if p.exists():
            for m in re.finditer(r"^\s*(\w+)\s*=\s*(0x[0-9A-Fa-f]+)\s*;", p.read_text(encoding="utf-8"), re.M):
                if m.group(1) not in defined:
                    absolute.setdefault(m.group(1), int(m.group(2), 16))
    overlays_named = [seg["name"] for seg in segments if seg.get("type") == "code" and seg.get("name")]
    # automatic names matched C uses that no symbol has (a twin's data, D_088EA738): the judge reads their address
    # from the name (SymbolTable.resolve), and so does the link
    for name, address in _auto_addresses((rows[(f["vram"], f["rom"])]["matched_source"] for f in functions if f["kind"] == "c"),
                                         defined, overlays_named).items():
        absolute.setdefault(name, address)
    # automatic names the assembly points at but nothing defines: splat names a data word that looks like an
    # address outside every segment (func_8C000000 in a game's data, a hardware or cached-mirror address) without
    # defining it, and undefined_funcs_auto.txt can miss it. The name carries the address, as for the C above.
    for name, address in _auto_addresses(asm_texts, defined, overlays_named).items():
        absolute.setdefault(name, address)
    # automatic names the data's C points at
    for name, address in _auto_addresses(((out / d["src"]).read_text(encoding="utf-8") for d in data_c),
                                         defined, overlays_named).items():
        absolute.setdefault(name, address)
    fn_json = []
    for f in functions:
        entry = {"name": f["name"], "seg": f["seg"], "vram": f["vram"], "rom": f["rom"], "asm": f["asm"]}
        if f.get('shared_delay'):
            entry['shared_delay'] = f['shared_delay']
        if f["kind"] == "c":
            entry["c"] = f["src"]
            # Splitter filenames can retain an old name after the C entry was renamed.
            if rows[(f["vram"], f["rom"])]["name"] != f["name"]:
                entry['symbol'] = rows[(f["vram"], f["rom"])]["name"]
            if rows[(f['vram'], f['rom'])]['id'] in sources:
                entry['shared_instance'] = rows[(f['vram'], f['rom'])]['id']
            if f.get('entry_only'):
                entry['entry_only']=True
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
        "compiler_ranges": cfg.get("compiler_ranges") or [], "function_compilers": cfg.get('function_compilers') or {}, "gp": cfg.get("gp") or 0,
        "big_endian": console.big_endian, "asm_preamble": console.asm_preamble,
        "as_flags": [*console.as_flags, "-G0", "-no-pad-sections", "-I", "include"],
        "ld_flags": ["-EB" if console.big_endian else "-EL", "--no-check-sections"],
        "data_mappings": entry_mappings,
        "assembly": objects, "segments": layout, "functions": fn_json, "overlay_functions": overlays, "overlay_total": len(excluded),
        "data": [{k: d[k] for k in ("name", "src", "obj", "vram", "size")} for d in data_c],
        # every named datum's address, for the judge steps (export_entry, `build.py check`): names the assembly
        # defines aren't in "symbols" (the link has them), and a function's C that reads one couldn't be judged
        "labels": {s.name: s.address for s in sorted(syms.by_name.values(), key=lambda s: s.address)
                   if s.kind != "func" and not AUTO_NAME.match(s.name)},
        "symbols": {k: v for k, v in sorted(absolute.items(), key=lambda kv: kv[1])},
    }
    # Verify linked program bytes against the compressed cartridge members before reporting an original-ROM match.
    original_name = cfg["rom"].get("program")
    if console.id == "n64" and original_name and original_name != image_name:
        from ..consoles.n64 import boot_gzip
        from ..consoles.n64.code import needs_verified_cartridge, unpack_code

        original = (work / original_name).read_bytes()
        from ..consoles.n64 import runtime_zlib
        manifest = work / runtime_zlib.MANIFEST
        try:
            runtime_programs = json.loads(manifest.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            runtime_programs = []
        runtime_verified = runtime_zlib.verify_analysis(original, image, runtime_programs)
        blocks, cursor = [], len(original)
        compressed = unpack_code(original)
        from ..consoles.n64 import paged_rnc_code

        paged = paged_rnc_code.verified_pages(original, image, compressed)
        if paged is None:
            raise ExportError('Paged compressed analysis differs from its original cartridge; reimport before exporting.')
        try:
            paged_rnc_code.require_manifest(work, image_name, original, paged)
        except ValueError as error:
            raise ExportError(str(error)) from error
        compressed += paged
        verified_blocks = needs_verified_cartridge(original, compressed)
        for offset, payload in compressed:
            cursor += -cursor % 0x10 + 0x2000
            if image[cursor:cursor + len(payload)] != payload:
                raise ExportError("compressed analysis export needs a verified reconstruction for every block")
            blocks.append({"rom": offset, "analysis": cursor, "size": len(payload)})
            cursor += len(payload)
        if verified_blocks and not runtime_verified:
            from ..consoles.n64.code import verify_unpacked_analysis
            if not verify_unpacked_analysis(original, image):
                raise ExportError("compressed analysis differs from its original cartridge and decoded blocks")
        gzip_boot_ranges = []
        paged_boot_ranges = []
        byte_cipher_ranges = []
        archive_analysis = False
        table_overlay_analysis = False
        if not blocks and not runtime_verified:
            gzip_boot_ranges = [entry for entry in split.code_ranges(configs[0]) if entry[1] <= len(original)]
            from ..consoles.n64 import runtime_byte_cipher
            if runtime_byte_cipher.verify_analysis(original, image, gzip_boot_ranges):
                byte_cipher_ranges, gzip_boot_ranges = gzip_boot_ranges, []
            elif not boot_gzip.verify_analysis(original, image, gzip_boot_ranges):
                from ..consoles.n64 import indexed_runtime_code
                from ..consoles.n64 import overlays as table_overlays
                table_overlay_analysis = table_overlays.verify_analysis(original, image)
                archive_analysis = not table_overlay_analysis and indexed_runtime_code.verify_analysis(original, image)
                if not archive_analysis and not table_overlay_analysis:
                    from ..consoles.n64 import indexed_tlb_code
                    if indexed_tlb_code.verify_analysis(original, image, gzip_boot_ranges):
                        paged_boot_ranges = gzip_boot_ranges
                    elif not runtime_zlib.verify_analysis(original, image, runtime_programs):
                        raise ExportError("expanded analysis image has no verified compressed-block reconstruction")
                gzip_boot_ranges = []
        cartridge = f"baserom.cartridge{ext}"
        (out / cartridge).write_bytes(original)
        build["cartridge"] = {"image": cartridge, "sha1": hashlib.sha1(original).hexdigest(), "blocks": blocks}
        if verified_blocks and not runtime_verified:
            build["cartridge"]["verified_blocks"] = True
        if gzip_boot_ranges:
            build["cartridge"]["gzip_boot_ranges"] = gzip_boot_ranges
        if archive_analysis:
            build["cartridge"]["indexed_archive"] = True
        if table_overlay_analysis:
            build["cartridge"]["table_overlays"] = True
        if paged_boot_ranges:
            build["cartridge"]["paged_boot_ranges"] = paged_boot_ranges
        if byte_cipher_ranges:
            build["cartridge"]["byte_cipher_ranges"] = byte_cipher_ranges
        if runtime_verified or runtime_programs and not blocks:
            build["cartridge"]["runtime_zlib"] = runtime_programs
    build["tools"] = standalone_tools(build)
    (out / "build.json").write_text(json.dumps(build, indent=1), encoding="utf-8")
    (out / "requirements.txt").write_text(standalone_requirements(), encoding="utf-8")
    shutil.copyfile(Path(__file__).with_name("export_build.py"), out / "build.py")
    shutil.copyfile(Path(__file__).with_name("export_entry.py"), out / "export_entry.py")
    units_json = []
    for f in functions:
        unit = {"name": f"{f['seg']}/{f['name']}", "target_path": f["obj_asm"],
                "metadata": {"complete": f["kind"] == "c", "source_path": f.get("src")}}
        if f["kind"] == "c":
            unit["base_path"] = f["obj"]
        units_json.append(unit)
    (out / "objdiff.json").write_text(json.dumps({"build_base": False, "build_target": False, "units": units_json}, indent=2),
                                      encoding="utf-8")
    matched = sum(1 for f in functions if f["kind"] == "c") + len(overlays)
    total_functions = len(functions) + len(analysis_only)
    _write_docs(out, proj["name"], console.name, base, matched, total_functions, as_fallback)
    if overlays:
        with (out / 'README.md').open('a', encoding='utf-8') as readme:
            readme.write("\nMatched USO text is compiled and checked against the original relocation bindings. "
                         "The build writes the verified bytes into the original raw or Yay0 text section. "
                         "Unmatched text and the original relocation and data sections remain cartridge inputs.\n")
    if cartridge := build.get("cartridge"):
        readme = out / "README.md"
        text = readme.read_text(encoding="utf-8")
        image_description = 'runtime-decoded analysis image' if cartridge.get('byte_cipher_ranges') else 'expanded analysis image'
        text = text.replace(f"1. Put your own copy of the game here as `{base}` (it is in `.gitignore`; never commit it).",
                            f"1. Keep both generated private inputs: `{base}` ({image_description}) and "
                            f"`{cartridge['image']}` (original normalized cartridge). Reimport and export your ROM "
                            "to regenerate them; the original cartridge alone is not the analysis input.")
        if cartridge.get('byte_cipher_ranges'):
            text += ("\nThe build verifies the linked analysis image against the audited runtime decoder and "
                     "then checks the original cartridge. Byte-changing edits require encoding the modified code.\n")
        elif (cartridge.get('runtime_zlib') or cartridge.get('indexed_archive') or cartridge.get('table_overlays') or cartridge.get('gzip_boot_ranges')
                or cartridge.get('paged_boot_ranges')):
            text += ("\nThe build checks the linked analysis image against the original compressed programs and "
                     "verifies the original cartridge. Byte-changing edits require recompression.\n")
        else:
            text += ("\nThe build first compares the expanded linked image, then reconstructs RNC method-1 blocks "
                     "from that linked output using the original compression template. It checks the final cartridge "
                     "against its fixed original checksum. Incompatible edits require a general compressor.\n")
        readme.write_text(text, encoding="utf-8")

    # everything made from the game itself stays local: build.py regenerates it from your copy
    (out / ".gitignore").write_text("build/\nbaserom*\nasm/\nassets/\n*.ld\n*_auto.txt\n.splat/\n*.d\n",
                                    encoding="utf-8")

    # 6. prove it
    log("building the exported project to check it rebuilds the game byte for byte")
    proc = verify_build([console_python(), "build.py"], out, log)
    identical = proc.returncode == 0 and "identical" in proc.stdout
    if not identical:
        log((proc.stdout + proc.stderr)[-3000:])
    return {"path": str(out), "identical": identical, "matched": matched, "functions": total_functions,
            "data": len(data_c),
            "fallback": as_fallback, "log": (proc.stdout + proc.stderr)[-3000:]}


_PART_FIELDS = ("url", "sha256", "file", "subdir", "platforms", "build", "recipe", "rosetta", "binary", "into", "executable")


def standalone_tools(build: dict) -> dict:
    """The pinned tools build.py fetches on a machine without decompdecomp: the binutils, every compiler the export
    names and the tools those run through (SN64's wibo and object converter), with their upstream archives and
    SHA-256 from toolchains.toml. A driver is one of decompdecomp's own standalone scripts: its source is recorded
    too. A compiler build.py can't run (a Linux-only runtime, a prelude) is left out: build.py then names it."""
    from . import export_recipes

    names = {build["compiler"].get("toolchain")}
    names |= {r.get("toolchain") for r in build.get("compiler_ranges") or ()}
    names |= {p.get("toolchain") for p in (build.get("function_compilers") or {}).values()}
    names |= {o.get("compiler", {}).get("toolchain") for o in build.get("overlay_functions") or ()}
    tools = {}
    for tid in sorted(n for n in names if n) + ["binutils-mips"]:
        try:
            tc = toolchains.get(tid)
        except toolchains.ToolchainError:
            continue
        if tid != "binutils-mips" and (tc.prelude or not (_runs_alone(tc) or tc.cc and not tc.cmd and not tc.requires)):
            continue
        tools[tid] = _pinned_tool(tc)
        for dep in tc.requires:
            tools[dep] = _pinned_tool(toolchains.get(dep))
        if tc.driver:
            driver = Path(toolchains.__file__).parent / tc.driver
            tools[driver.name] = {"name": f"decompdecomp's {driver.name}", "parts": [],
                                  "files": {driver.name: driver.read_text(encoding="utf-8")}}
    if any(part.get("build") in export_recipes._RECIPES for tool in tools.values() for part in tool["parts"]):
        tools[export_recipes.RECIPES] = {"name": "decompdecomp's compiler recipes (AGPL-3.0)", "parts": [],
                                       "files": export_recipes.recipe_files()}
    return tools


_STANDALONE_DRIVERS = {"consoles/n64/sn64.py"}  # imports only Python's standard library
_STANDALONE_BUILDS = {"", "psyq-obj-parser"}  # export_build.py's TOOL_BUILDS


def _runs_alone(tc) -> bool:
    """Whether export_build.py can run this compiler's driver and install everything it requires."""
    return bool(tc.cmd) and tc.driver in _STANDALONE_DRIVERS and all(
        (need := toolchains.get(dep)).build in _STANDALONE_BUILDS and (not need.requires or _runs_alone(need))
        and all(inner in tc.requires for inner in need.requires) for dep in tc.requires)


def _pinned_tool(tc) -> dict:
    tool = {"name": tc.name, "cc": list(tc.cc), "flags": list(tc.flags),
            "parts": [{k: part[k] for k in _PART_FIELDS if k in part} for part in tc.parts]}
    if tc.cmd and tc.driver:
        tool |= {"cmd": list(tc.cmd), "driver": Path(tc.driver).name, "requires": list(tc.requires)}
    if tc.build:
        tool["build"] = tc.build
    if tc.proprietary:
        tool["license"] = tc.license
    return tool


def standalone_requirements() -> str:
    """What build.py imports on a machine without decompdecomp. splat is pinned to the version this export was
    checked with (its output is what the build assembles); build.py reads ELF objects only through pyelftools' stable
    API, and its newest releases need Python 3.10 where macOS's own python3 is 3.9."""
    from importlib.metadata import PackageNotFoundError, version

    try:
        splat = f"splat64[mips]=={version('splat64')}"
    except PackageNotFoundError:
        splat = "splat64[mips]"
    lines = ["pyelftools>=0.29", splat]
    return "# python3 -m pip install -r requirements.txt (only needed without decompdecomp)\n" + "\n".join(lines) + "\n"


# The README's build steps; OLD_BUILD_STEP is what exports said before build.py was standalone.
BUILD_STEPS = """2. `python3 -m pip install -r requirements.txt` (Python 3.9 or later), unless decompdecomp is installed.
3. `python3 build.py`. With decompdecomp installed it uses decompdecomp's period compiler and assembler; without it,
   the first build downloads the same pinned compiler and binutils (checked against their SHA-256) into
   `~/.cache/decompdecomp-build` (`DECOMP_TOOLS` picks another folder). On macOS the MIPS binutils are built from
   their pinned source, as some compilers are on Apple Silicon: that needs Xcode's command line tools, and Intel
   programs run under Rosetta. Before it downloads proprietary software the build asks; `DECOMP_ACCEPT_LICENSES=1`
   answers yes. Only `python3 build.py check NAME`, which uses its matcher, needs decompdecomp."""
OLD_BUILD_STEP = ("2. `python3 build.py` (it uses decompdecomp's period compiler and assembler, "
                  "so decompdecomp must be installed).")


def _write_docs(out: Path, title: str, console_name: str, base: str, matched: int, total: int, fallback) -> None:
    notes = "".join(f"\n- `{n}`: kept as assembly, {why}" for n, why in fallback)
    (out / "README.md").write_text(f"""# {title} (decompilation)

A matching decompilation of {title} for the {console_name}, started with {DECOMPDECOMP}.
{matched} of {total} functions are C that compiles to exactly the original code; the rest are still assembly.
`build.py` rebuilds the game from this tree and checks it against your original, byte for byte.

{START_YOUR_OWN}

## Build

1. Put your own copy of the game here as `{base}` (it is in `.gitignore`; never commit it).
{BUILD_STEPS}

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
