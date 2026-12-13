"""Create objdiff references from a verified splat image or a byte-exact, fully linked rebuild.

Only explicit code/data mappings are supported. A private all-assembly split supplies the reference bytes and
relocations; linking those references must reproduce every initialized section's original image range before
any objdiff configuration is published. Existing configurations and expected objects are never replaced.
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml
from elftools.common.exceptions import ELFError
from elftools.elf.elffile import ELFFile

from .. import limits, toolchains
from ..hostenv import NO_WINDOW, console_python
from .project import STATE, ForkError

MAX_UNITS = 4000  # (a decomp of ~2,100 objects: Paper Mario's; the same as maprefs.MAX_UNITS)
TIMEOUT = 180
SYMBOL = re.compile(r"[A-Za-z_.$][\w.$]*")
ADDRESS_COMMENT = re.compile(r"/\* [0-9A-Fa-f]+ ([0-9A-Fa-f]{8})")
ADDRESS_NAME = re.compile(r"(?:\.L|D_|func_|jtbl_)([0-9A-Fa-f]{4,8})(?:_[A-Za-z0-9_.$]+)?")


def inside(root: Path, value: str) -> Path:
    """Generated references may not write through external or symlinked project paths."""
    if not isinstance(value, (str, Path)):
        raise ForkError("automatic objdiff setup needs file paths written as strings in the splat config")
    path = (root / value).resolve()
    if path != root and root not in path.parents:
        raise ForkError("automatic objdiff setup needs paths inside this checkout; adjust its splat config first")
    return path


def digest(path: Path) -> str:
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha1').hexdigest()


def config_sha1(config_path: Path, config: dict) -> str | None:
    """The original ROM's SHA-1 a splat config names: its own `sha1`, else the `<config name>.sha1` file beside it
    (projects whose Makefile checks the ROM against that file leave it out of the yaml)."""
    options = config.get('options') if isinstance(config.get('options'), dict) else {}
    found = config.get('sha1') or options.get('sha1')
    if found:
        return found
    for name in (config_path.stem, options.get('basename')):
        side = config_path.parent / f'{name}.sha1' if name else None
        try:
            words = side.read_text(encoding='utf-8', errors='replace').split() if side and side.is_file() else []
        except OSError:
            words = []
        if words and re.fullmatch(r'[0-9a-fA-F]{40}', words[0]):
            return words[0]
    return None


def run(command: list[str], root: Path, log) -> None:
    result = subprocess.run(limits.capped(command), cwd=root, capture_output=True, text=True, encoding='utf-8',
                            errors='replace', timeout=TIMEOUT, stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)
    if result.returncode:
        raise ForkError("automatic objdiff reference step failed:\n" + (result.stdout + result.stderr)[-3000:])
    if result.stdout:
        log(result.stdout[-1000:])


def binary_span(path: Path) -> int | None:
    """Bound objcopy's flat output using section load addresses, including gaps.

    Default MIPS linker scripts can put ABI metadata far from .text. Filling that
    gap can take minutes and gigabytes even for a tiny input ELF.
    """
    try:
        with path.open('rb') as stream:
            elf = ELFFile(stream)
            loads = [segment for segment in elf.iter_segments() if segment['p_type'] == 'PT_LOAD']
            ranges = []
            for section in elf.iter_sections():
                if not section['sh_flags'] & 2 or section['sh_type'] == 'SHT_NOBITS' or not section['sh_size']:
                    continue
                address = section['sh_addr']
                for segment in loads:
                    if segment.section_in_segment(section):
                        address += segment['p_paddr'] - segment['p_vaddr']
                        break
                ranges.append((address, address + section['sh_size']))
            return max(end for _, end in ranges) - min(start for start, _ in ranges) if ranges else 0
    except (OSError, ELFError, ValueError):
        return None


def _through_header_crc(root: Path, build_dir: Path, elves, image_path: Path, sha1: str, objcopy: Path,
                        binary: Path) -> list[Path]:
    """Most cartridge builds finish the ELF's flat binary with two steps of their own: the header's CRC pair (bytes
    0x10-0x17, computed from everything after the first 0x1000 bytes) and padding to the cartridge size. An ELF
    counts when the project has built a cartridge that is exactly the original (the SHA-1 above, so both steps
    reproduce) and its flat binary equals the original in every other byte, the tail being one repeated fill byte."""
    size = image_path.stat().st_size
    built = [p for p in (*build_dir.rglob('*'), *root.glob('*')) if p.is_file() and p != image_path
             and p.suffix.lower() in ('.z64', '.n64', '.v64') and p.stat().st_size == size and digest(p) == sha1]
    if not built:
        return []
    original = image_path.read_bytes()
    matches = []
    for elf in sorted(elves):
        if binary_span(elf) is None:
            continue
        for fill in ([], ['--gap-fill', '0xff']):
            try:
                run([str(objcopy), '-O', 'binary', *fill, str(elf), str(binary)], root, log=lambda *_: None)
            except (ForkError, subprocess.TimeoutExpired):
                break
            data = binary.read_bytes()
            if (len(data) <= size and len(data) > 0x1000 and data[:0x10] == original[:0x10]
                    and data[0x18:] == original[0x18:len(data)] and len(set(original[len(data):])) <= 1):
                matches.append(elf)
                break
    return matches


def binary_code_coverage(config: dict) -> list[str]:
    """Binary pieces inside code segments may contain functions, but have no objdiff units."""
    count = 0
    for segment in config.get('segments', []):
        if not isinstance(segment, dict) or segment.get('type') != 'code':
            continue
        for entry in segment.get('subsegments') or []:
            kind = entry.get('type') if isinstance(entry, dict) else entry[1] if isinstance(entry, list) and len(entry) > 1 else None
            if kind in ('bin', 'textbin'):
                count += 1
    return ([f'{count} binary piece{"s" if count != 1 else ""} in code segments may contain code and are not represented as functions.'] if count else [])


def verified_rebuild(project, config_path: Path, config: dict, image_path: Path, sha1: str, log) -> bool:
    """Freeze linked code objects only when objcopy of the ELF reproduces the complete original image.

    This covers overlay layouts that cannot be split into independent ROM-derived objects. The linker map
    must locate each included object's nonempty text; unused or data-only objects are left out.
    Assembly stays target-only, and binary program blobs get a coverage warning.
    """
    root = project.root.resolve()
    if digest(image_path) != sha1:
        raise ForkError("the decompressed image no longer matches the splat config's SHA-1")
    options = config['options']
    build_dir = inside(root, options.get('build_path', 'build'))
    source_dir = inside(root, options.get('src_path', 'src'))
    if not build_dir.is_dir():
        raise ForkError("a verified overlay import needs the project's built objects")
    directory = toolchains.require('binutils-mips')
    objcopy = next((p for p in (directory / 'mips-ps2-decompals-objcopy',
                                directory / 'bin' / 'mips-ps2-decompals-objcopy') if p.is_file()), None)
    if objcopy is None:
        raise ForkError("the installed MIPS reference tools are missing objcopy")
    matches = []
    parent = inside(root, STATE)
    parent.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='verified-rebuild-', dir=parent) as temp:
        binary = Path(temp) / 'rebuilt.z64'
        configured = inside(root, options.get('elf_path', str(build_dir.relative_to(root) / 'project.elf')))
        elves = (set(build_dir.glob('*.elf')) | set(root.glob('*.elf'))  # (a Makefile that links in the project root)
                 | ({configured} if configured.is_file() else set()))
        for elf in sorted(elves):
            span = binary_span(elf)
            if span is None or span > image_path.stat().st_size:
                continue  # No gap-fill choice can shrink a flat ELF into the original image.
            # Cartridge link scripts commonly leave FF-filled gaps. Both layouts must satisfy the same
            # complete original-image hash; no payload bytes are supplied from the original here.
            for fill in ([], ['--gap-fill', '0xff'],
                         ['--gap-fill', '0xff', f'--pad-to={image_path.stat().st_size:#x}']):
                try:
                    run([str(objcopy), '-O', 'binary', *fill, str(elf), str(binary)], root, log=lambda *_: None)
                except (ForkError, subprocess.TimeoutExpired):
                    continue  # Not every linked ELF has a flat cartridge layout.
                if digest(binary) == sha1:
                    matches.append(elf)
                    break
        if not matches:
            matches = _through_header_crc(root, build_dir, elves, image_path, sha1, objcopy, binary)
        if len(matches) > 1:
            # A preliminary and final ELF may produce the same ROM; only the final link usually has a map.
            mapped = [elf for elf in matches if elf.with_suffix('.map').is_file()
                      or (root / (elf.stem + '.map')).is_file()]
            if len(mapped) == 1:
                matches = mapped
        if len(matches) != 1:
            raise ForkError("overlay references need exactly one ELF whose complete binary matches the original "
                            "image's SHA-1")
    elf = matches[0]
    paired = elf.with_suffix('.map')
    root_map = root / (elf.stem + '.map')
    maps = ([paired] if paired.is_file() else [root_map] if root_map.is_file()
            else list(elf.parent.glob('*.map')))
    if len(maps) != 1:
        raise ForkError("overlay references need one linker map paired with the matching ELF")
    mapped = maps[0].read_text(errors='replace', encoding='utf-8')
    mapped_text = set(re.findall(r'^\s*\.text\s+0x[0-9A-Fa-f]+\s+0x[1-9A-Fa-f][0-9A-Fa-f]*\s+(\S+\.o)\s*$',
                                 mapped, re.M))
    units, binary_assembly = [], []
    assembly_dir = inside(root, options.get('asm_path', 'asm'))
    sources = set(source_dir.rglob('*.c')) | set(source_dir.rglob('*.s')) | set(assembly_dir.rglob('*.s'))
    # Versioned builds can link shared sources outside Splat's selected src_path. Follow the verified map,
    # rather than assuming that directory contains every compiled unit.
    for name in mapped_text:
        object_path = inside(root, name)
        try:
            relative = object_path.relative_to(build_dir)
        except ValueError:
            continue
        stem = relative.with_suffix('')
        candidates = [stem] if stem.suffix in ('.c', '.s') else [stem.with_suffix('.c'), stem.with_suffix('.s')]
        sources.update(root / candidate for candidate in candidates if (root / candidate).is_file())
    sources = sorted(sources, key=lambda path: (path.suffix != '.c', path.as_posix()))
    claimed = set()
    for source in sources:
        relative = source.relative_to(root)
        candidates = [build_dir / (str(relative) + '.o'), build_dir / relative.with_suffix('.o')]
        linked = [p for p in candidates if p.is_file() and p.relative_to(root).as_posix() in mapped_text]
        if len(linked) > 1:
            raise ForkError(f'ambiguous linked objects for {relative}; configure objdiff manually')
        if linked:
            if source.suffix == '.s' and re.search(r'^\s*\.incbin\b', source.read_text(encoding='utf-8'), re.M):
                binary_assembly.append(relative.as_posix())
                continue  # A program blob is not one known function; retain an explicit coverage warning.
            base = linked[0]
            if base in claimed:
                continue  # Some projects keep both C and assembly sources for the same linked object.
            claimed.add(base)
            object_name = base.relative_to(root).as_posix()
            if base.stat().st_mtime_ns > elf.stat().st_mtime_ns:
                raise ForkError(f'{object_name} changed after the verified ELF was linked; rebuild the project')
            units.append((source, base))
    if not units or len(units) > MAX_UNITS:
        raise ForkError(f"the verified overlay rebuild has {len(units)} linked code objects; supported range is "
                        f"1–{MAX_UNITS}")
    destination = inside(root, STATE + '/objdiff-references')
    if destination.exists():
        raise ForkError("existing automatic reference files were retained; restore their objdiff.json or set up manually")
    version = config_path.name.removeprefix('decompressed.').removesuffix('.yaml')
    make_args = [f'VERSION={version}'] if version != config_path.stem else []
    selected = next((v for v, path in project._splat_version_configs().items()
                     if path.resolve() == config_path.resolve()), None)
    if selected:
        make_args = [f'VERSION={selected}']
    with tempfile.TemporaryDirectory(prefix='reference-stage-', dir=parent) as temporary:
        work = Path(temporary)
        entries = []
        for source, base in units:
            target = work / 'targets' / base.relative_to(build_dir)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(base, target)
            # Keep objdiff unit identities and exported paths stable across Windows and POSIX hosts.
            entry = {'name': source.relative_to(root).with_suffix('').as_posix(),
                     'target_path': (destination / target.relative_to(work)).relative_to(root).as_posix()}
            if source.suffix == '.c':
                entry.update(base_path=base.relative_to(root).as_posix(),
                             metadata={'source_path': source.relative_to(root).as_posix()})
            else:
                # Splat output is often ignored and a later clean removes it. Keep the assembly
                # used for the verified object beside the reference so drafts can still read it.
                if root not in source.resolve().parents:
                    raise ForkError('assembly source leaves the checkout; no reference files were created')
                if source.stat().st_mtime_ns > base.stat().st_mtime_ns:
                    raise ForkError(f'{source.relative_to(root)} changed after its verified object; rebuild the project')
                saved = work / 'assembly' / source.relative_to(root)
                saved.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, saved)
                entry['metadata'] = {
                    'assembly_source': source.relative_to(root).as_posix(),
                    'draft_assembly': (destination / saved.relative_to(work)).relative_to(root).as_posix(),
                }
            entries.append(entry)
        pending = work / 'objdiff.json'
        ninja = not any((root / name).is_file() for name in ('Makefile', 'makefile', 'GNUmakefile')) and (root / 'build.ninja').is_file()
        pending.write_text(json.dumps({'custom_make': 'ninja' if ninja else 'make', 'custom_args': [] if ninja else make_args,
                                       'build_target': False, 'build_base': True, 'units': entries,
                                       'coverage_notes': ([f'{len(binary_assembly)} linked binary assembly images '
                                           'are not split into functions and are excluded from function progress.']
                                           if binary_assembly else []) + binary_code_coverage(config)}, indent=2) + '\n',
                           encoding='utf-8')
        if (root / 'objdiff.json').exists():
            raise ForkError("objdiff.json appeared during setup; the existing configuration was retained")
        try:
            shutil.move(str(work), destination)
            os.link(destination / 'objdiff.json', root / 'objdiff.json')
        except OSError:
            shutil.rmtree(destination, ignore_errors=True)
            raise
    log(f'Generated objdiff.json with {len(entries)} objects from a byte-exact rebuilt image; '
        f'{sum(1 for source, _ in units if source.suffix == ".s")} assembly units have no C candidate. '
        f'{len(binary_assembly)} binary assembly images are excluded from function progress.')
    return True


DICT_SECTIONS = ('bss', '.bss', 'data', '.data', 'rodata', '.rodata', 'rdata', '.rdata')


def resolve_auto_offsets(entries: list) -> list:
    """Give each `auto` subsegment start the offset splat gives it: the end of the entry before it, which runs to the
    next entry that names an offset, so the auto entry is empty and starts where that next entry does."""
    resolved = list(entries)
    for index, entry in enumerate(resolved):
        if isinstance(entry, list) and entry and entry[0] == 'auto':
            following = next((e[0] for e in resolved[index + 1:]
                              if isinstance(e, list) and e and isinstance(e[0], int)), None)
            if following is None:
                raise ForkError("automatic objdiff setup needs explicit numeric subsegment offsets")
            resolved[index] = [following, *entry[1:]]
    return resolved


def plan(root: Path, config: dict, *, independent: bool = False, prefer: tuple[str, ...] = (),
         unbuilt: frozenset[str] = frozenset()) -> list[dict]:
    """Accept linear code mappings; C units have candidates, assembly units remain source-less targets."""
    options = config.get('options', {})
    source_root = options.get('src_path', 'src')
    build_root = options.get('build_path', 'build')
    if build_root.isupper() and not (root / build_root).exists():
        build_root = 'build'  # (a placeholder the project's Makefile fills in: -DBUILD_PATH=build/us)
    units = []
    segments = config.get('segments', [])
    if not isinstance(segments, list):
        raise ForkError("automatic objdiff setup needs a list of explicit splat segments")
    # Prefer a verified whole rebuild for overlays; independent mode verifies original sections instead.
    if not independent and any(isinstance(segment, dict) and segment.get('type') == 'code'
           and any(key in segment for key in ('exclusive_ram_id', 'compressed', 'decompressor'))
           for segment in segments):
        raise ForkError("automatic objdiff setup cannot yet verify compressed or overlay code segments")
    for segment in segments:
        if not isinstance(segment, dict):
            # (a top-level `[start, type, name]` is one data segment: a project's own types, from its splat
            # extension, such as a compressed asset, hold no code of their own)
            if isinstance(segment, list) and segment and isinstance(segment[0], int) and (
                    len(segment) == 1 or segment[1] in ('header', 'bin', 'pad')
                    or (isinstance(segment[1], str) and segment[1] not in ('c', 'cpp', 'asm', 'hasm', 'code'))):
                continue
            raise ForkError("automatic objdiff setup needs explicit splat segment mappings; set this project up manually")
        if segment.get('type') != 'code' or segment.get('extract') is False:
            continue  # (extract: false: splat writes nothing for it, so there is no reference to derive)
        if not isinstance(segment.get('start'), int) or not isinstance(segment.get('vram'), int):
            raise ForkError("automatic objdiff setup needs a numeric start and vram for each code segment")
        if any(key in segment for key in ('compressed', 'decompressor')) or (not independent and 'exclusive_ram_id' in segment):
            raise ForkError("automatic objdiff setup cannot yet verify compressed or overlay code segments")
        entries = segment.get('subsegments', [])
        if not isinstance(entries, list):
            raise ForkError("automatic objdiff setup needs a list of explicit splat subsegments")
        entries = resolve_auto_offsets(entries)
        for index, entry in enumerate(entries):
            if isinstance(entry, dict) and entry.get('type') in DICT_SECTIONS:
                continue  # (written with its own start/vram: its unit's address comes from `sections` below)
            if isinstance(entry, dict) and entry.get('type') not in ('c', 'asm', 'hasm', 'cpp', 'pad', 'textbin'):
                continue  # (a project's own data segment type, from its splat extension: no code of its own to count)
            if not isinstance(entry, list) or len(entry) < 2:
                raise ForkError("automatic objdiff setup does not support this splat subsegment layout yet")
            offset, kind = entry[:2]
            if not isinstance(offset, int) or not isinstance(kind, str):
                raise ForkError("automatic objdiff setup needs explicit numeric subsegment offsets")
            if independent and kind == 'pad':
                continue
            if kind not in ('c', 'cpp', 'asm', 'hasm', 'data', 'rodata', 'bss', '.data', '.rodata', '.bss', 'bin',
                            'rdata', '.rdata', 'ctors', '.ctors', 'dtors', '.dtors', 'textbin', 'databin', 'rodatabin'):  # (rdata: splat's other spelling of rodata; the
                # constructor and destructor tables are data no unit's functions are counted from)
                raise ForkError(f"automatic objdiff setup does not support splat subsegment {kind!r} yet")
            if kind not in ('c', 'cpp', 'asm', 'hasm'):
                continue
            following = entries[index + 1] if index + 1 < len(entries) else None
            if isinstance(following, list) and following and following[0] == offset:
                continue  # An explicitly empty code subsegment has no function denominator.
            name = str(entry[2]) if len(entry) > 2 else f'{offset:X}'
            name = (Path(str(segment.get('dir', ''))) / name).as_posix()
            raw_name, outside_src = name, False
            if '..' in Path(name).parts and '\\' not in name and ':' not in name and not Path(name).is_absolute():
                # (`../lib/nusys/nuboot` under src: a library's source the project builds; named by its place in the
                # checkout, which must still be inside it)
                full = os.path.normpath((Path(source_root) / name).as_posix()).replace(os.sep, '/')
                if full != '..' and not full.startswith('../') and not os.path.isabs(full):
                    name, outside_src = full, True
            if Path(name).is_absolute() or '..' in Path(name).parts or '\\' in name or ':' in name:
                raise ForkError("automatic objdiff setup needs relative unit names without parent paths")
            source = base = None
            if kind in ('c', 'cpp'):
                extension = '.c' if kind == 'c' else '.cpp'
                bare = str(entry[2]) if len(entry) > 2 else name
                if (not outside_src and segment.get('dir') and bare != name
                        and not (root / source_root / (name + extension)).is_file()
                        and (root / source_root / (bare + extension)).is_file()):
                    name = bare  # (the names already carry their folder: src/code0/main under dir code0)
                source = inside(root, name + extension if outside_src else str(Path(source_root) / (name + extension)))
                relative = source.relative_to(root)
                candidates = [inside(root, str(Path(build_root) / relative.with_suffix('.o'))),
                              inside(root, str(Path(build_root) / (str(relative) + '.o')))]
                built = [path for path in candidates if path.is_file()]
                if not built:  # (a per-version build folder: build/us/src/code0/main.c.o)
                    folders = {root / build_root, root / 'build'}
                    built = sorted({path for folder in folders for path in (
                        *folder.glob(f'*/{relative.with_suffix(".o").as_posix()}'),
                        *folder.glob(f'*/{relative.as_posix()}.o')) if path.is_file()})
                if source.is_file() and not built and relative.as_posix() in unbuilt:
                    # (a Decompkit unit whose compiler can't run here, forks/decompkit.py: measured as code with no
                    # source yet, not refused for the whole project)
                    unit = {'name': name, 'source': None, 'base': None, 'offset': offset, 'unbuilt': True,
                            'vram': segment['vram'] + offset - segment['start'],
                            'delta': segment['start'] - segment['vram']}
                    units.append(unit)
                    continue
                if not source.is_file() or not built:
                    raise ForkError("automatic objdiff setup needs the project's C objects built first; follow its README")
                if len(built) > 1 and prefer:  # (a build folder per release: the one the project verifies this ROM in)
                    built = [path for path in built if any(path.relative_to(root).as_posix().startswith(p + '/')
                                                           for p in prefer)] or built
                if len(built) != 1:
                    raise ForkError(f"ambiguous built objects for {relative}; remove stale build outputs or configure objdiff manually")
                base = built[0]
            unit = {'name': name, 'source': source, 'base': base, 'offset': offset,
                    'vram': segment['vram'] + offset - segment['start'],
                    'delta': segment['start'] - segment['vram']}
            if outside_src:
                unit['raw'] = raw_name
            mapped_sections = {}
            for sibling in entries:
                if isinstance(sibling, dict) and sibling.get('type') in DICT_SECTIONS:
                    sibling_name = (Path(str(segment.get('dir', ''))) / str(sibling.get('name', ''))).as_posix()
                    if sibling_name in (name, raw_name) and isinstance(sibling.get('vram'), int):
                        section = str(sibling['type']).lstrip('.')
                        mapped_sections['.' + {'rdata': 'rodata'}.get(section, section)] = sibling['vram']
                    continue
                if not isinstance(sibling, list) or len(sibling) < 3 or not isinstance(sibling[0], int):
                    continue
                section = str(sibling[1]).lstrip('.')
                section = 'rodata' if section == 'rdata' else section
                sibling_name = (Path(str(segment.get('dir', ''))) / str(sibling[2])).as_posix()
                if section in ('data', 'rodata') and sibling_name in (name, raw_name):
                    mapped_sections['.' + section] = segment['vram'] + sibling[0] - segment['start']
            if mapped_sections:
                unit['sections'] = mapped_sections
            units.append(unit)
    if not units or len(units) > MAX_UNITS or len({u['name'] for u in units}) != len(units):
        raise ForkError("automatic objdiff setup needs distinct code units in a supported splat layout")
    return units


def symbols(elf_path: Path) -> dict[str, int]:
    with elf_path.open('rb') as stream:
        elf = ELFFile(stream)
        table = elf.get_section_by_name('.symtab')
        if table is None:
            raise ForkError("automatic objdiff setup needs the project's unstripped linked ELF")
        return {symbol.name: symbol['st_value'] for symbol in table.iter_symbols()
                if SYMBOL.fullmatch(symbol.name) and symbol['st_shndx'] != 'SHN_UNDEF'}


def verify(elf_path: Path, image: bytes, unit: dict) -> None:
    """Check resolved executable bytes, not only disassembly similarity or compiler output."""
    with elf_path.open('rb') as stream:
        elf = ELFFile(stream)
        text = elf.get_section_by_name('.text')
        if text is None or not text['sh_size']:
            raise ForkError("generated objdiff reference has no code")
        for section in elf.iter_sections():
            if not section['sh_flags'] & 2 or section['sh_type'] == 'SHT_NOBITS' or not section['sh_size']:
                continue
            # Only explicitly mapped initialized sections may contribute bytes to a reference.
            if section.name not in ('.text', '.data', '.rodata'):
                raise ForkError(f"generated reference has an unsupported allocated section: {section.name}")
            start = section['sh_addr'] + unit['delta']
            end = start + section['sh_size']
            if start < 0 or end > len(image) or section.data() != image[start:end]:
                raise ForkError(f"ROM-derived objdiff reference bytes of {unit.get('name', 'a unit')} ({section.name}) did not "
                                "verify; configure this project manually")


def non_ascii_strings(folder: Path) -> bool:
    """Whether any generated assembly holds a string directive with text outside ASCII."""
    for path in folder.rglob('*.s'):
        try:
            text = path.read_text(encoding='utf-8', errors='replace')
        except OSError:
            continue
        if any(not line.isascii() and re.search(r'\.(?:asciz|ascii)\b', line) for line in text.splitlines()):
            return True
    return False


def combine_parts(texts: list[str]) -> str:
    """Join a unit's code and data assembly; an `.include` an earlier part already made is dropped from the later
    ones (each file brings the project's macro.inc, and including it twice redefines every macro)."""
    seen, out = set(), []
    for text in texts:
        lines = []
        for line in text.splitlines():
            if re.match(r'\s*\.include\s+"[^"]+"\s*$', line):
                if line.strip() in seen:
                    continue
                seen.add(line.strip())
            lines.append(line)
        out.append('\n'.join(lines))
    return '\n'.join(out)


def assemble(root: Path, work: Path, unit: dict, definitions: dict, image: bytes, assembler: str,
             linker: str, flags: tuple, log) -> Path:
    name = unit['name']
    raw = unit.get('raw', name)  # (a name with `..` is where splat wrote it: asm/../lib/x.s is lib/x.s)
    text = Path(os.path.normpath(work / 'asm' / (raw + '.s')))
    if not text.is_file() and Path(os.path.normpath(work / 'src' / (raw + '.s'))).is_file():
        text = Path(os.path.normpath(work / 'src' / (raw + '.s')))  # (hasm_in_src_path: written beside the sources)
    parts = [text] if text.is_file() else []
    sections = {'.text': unit['vram']}
    for section in ('data', 'rodata', 'bss'):
        path = Path(os.path.normpath(work / 'asm/data' / (raw + '.' + section + '.s')))
        if path.exists():
            match = ADDRESS_COMMENT.search(path.read_text(encoding='utf-8'))
            configured = unit.get('sections', {}).get('.' + section)
            if configured is None and not match:
                raise ForkError("cannot establish a reference data section's original address")
            sections['.' + section] = configured if configured is not None else int(match[1], 16)
            parts.append(path)
    if not parts:
        return None  # (a zero-size code unit: splat wrote no assembly, so there are no bytes to verify or compare)
    source = work / 'combined' / (name + '.s')
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_text(combine_parts([path.read_text(encoding='utf-8') for path in parts]), encoding='utf-8')
    target = work / 'objects' / (name + '.o')
    target.parent.mkdir(parents=True, exist_ok=True)
    run([assembler, *flags, '-I', str(work / 'include'), '-I', str(root / 'include'),
         '-o', str(target), str(source)], root, log)
    definitions = dict(definitions)
    with target.open('rb') as stream:
        elf = ELFFile(stream)
        for symbol in elf.get_section_by_name('.symtab').iter_symbols():
            match = ADDRESS_NAME.fullmatch(symbol.name)
            if symbol['st_shndx'] == 'SHN_UNDEF' and match:
                definitions[symbol.name] = int(match[1], 16)
    script = target.with_suffix('.ld')
    script.write_text('\n'.join(f'PROVIDE({name} = {hex(value)});' for name, value in definitions.items())
                      + '\nSECTIONS {\n' + '\n'.join(f'{name} {hex(value)} : {{ *({name}) }}'
                                                       for name, value in sections.items())
                      + '\n/DISCARD/ : { *(.reginfo) *(.MIPS.abiflags) }\n}\n', encoding='utf-8')
    linked = target.with_suffix('.elf')
    run([linker, *(flag for flag in flags if flag in ('-EB', '-EL')), '-T', str(script), '-e', hex(unit['vram']), '--no-check-sections', '-o', str(linked), str(target)],
        root, log)
    verify(linked, image, unit)
    return target



def source_symbol_mappings(target: Path, base: Path, definitions: dict[str, int], vram: int) -> dict[str, str]:
    """Pair a generated name with its unique linked C function, without changing the byte comparison."""
    try:
        with target.open('rb') as stream:
            elf = ELFFile(stream)
            targets = [(s.name, s['st_value']) for s in elf.get_section_by_name('.symtab').iter_symbols()
                       if s['st_info']['type'] == 'STT_FUNC' and isinstance(s['st_shndx'], int)]
        with base.open('rb') as stream:
            elf = ELFFile(stream)
            candidates = {s.name for s in elf.get_section_by_name('.symtab').iter_symbols()
                          if s['st_info']['type'] == 'STT_FUNC' and isinstance(s['st_shndx'], int)}
    except (OSError, ELFError, AttributeError):
        return {}  # A missing or unfinished candidate still gets its original reference.
    mappings = {}
    for name, offset in targets:
        if name in candidates:
            continue
        aliases = [symbol for symbol in candidates if definitions.get(symbol) == vram + offset]
        if len(aliases) == 1:
            mappings[name] = aliases[0]
    return mappings


def reference_symbols(work: Path) -> dict[str, int]:
    """Original addresses printed by the disassembler, including labels shared across code units.

    A candidate ELF can have shifted addresses while its decompilation is incomplete. Reference labels must
    come from the pinned input instead. Every resolved reference section is still compared byte for byte.
    """
    definitions = {}
    for path in sorted((work / 'asm').rglob('*.s')):
        pending = []
        for line in path.read_text(encoding='utf-8').splitlines():
            label = re.match(r'\s*(?:glabel|dlabel|jlabel|alabel)\s+([A-Za-z_.$][\w.$]*)\s*$', line)
            local = re.match(r'\s*([A-Za-z_.$][\w.$]*):\s*$', line)
            if label or local:
                pending.append((label or local)[1])
            address = ADDRESS_COMMENT.search(line)
            if address:
                value = int(address[1], 16)
                for name in pending:
                    if name in definitions and definitions[name] != value:
                        raise ForkError('the original reference assembly has ambiguous symbol addresses')
                    definitions[name] = value
                pending.clear()
    for name in ('undefined_funcs.txt', 'undefined_syms.txt'):
        path = work / name
        if path.is_file():
            for symbol, value in re.findall(r'^\s*([A-Za-z_.$][\w.$]*)\s*=\s*(0x[0-9A-Fa-f]+)\s*;',
                                             path.read_text(encoding='utf-8'), re.M):
                definitions.setdefault(symbol, int(value, 16))
    return definitions


def verified_build_folders(root: Path, sha1: str) -> tuple[str, ...]:
    """The build folders a checksum file of the project names for this ROM (`<sha1>  build/ntsc/game.z64`)."""
    found = []
    for path in sorted(root.glob('*.sha1')) + sorted(root.glob('*/*.sha1')):
        try:
            text = path.read_text(encoding='utf-8', errors='replace')
        except OSError:
            continue
        for named in re.findall(rf'{re.escape(sha1.lower())}\s+\*?(\S+)', text.lower()):
            parent = Path(named).parent.as_posix()
            if parent not in ('', '.') and not parent.startswith(('..', '/')):
                found.append(parent)
    return tuple(found)


def built_image_sha1(root: Path, image_path: Path) -> str | None:
    """The SHA-1 of the splat target when the config names none and the target is an image the project derives from
    the game (an expanded or decompressed copy under build/): the Makefile's own literal `SHA1 := <hash>` of the
    finished ROM, found as a built file, proves the game is the right one, so the derived image is the original."""
    try:
        make = (root / 'Makefile').read_text(encoding='utf-8', errors='replace')
    except OSError:
        return None
    named = re.search(r'^SHA1\s*[:?]?=\s*([0-9a-fA-F]{40})\s*$', make, re.M)
    if not named or not image_path.is_file() or not image_path.is_relative_to(root / 'build'):
        return None
    wanted = named[1].lower()
    for built in sorted((root / 'build').glob('*')):
        if built != image_path and built.suffix in ('.z64', '.bin', '.rom', '.n64') and built.is_file() \
                and digest(built) == wanted:
            return digest(image_path)
    return None


def generate(project, config_path: Path, config: dict, console, log=print) -> bool:
    """Publish references and objdiff.json only after the complete set passes verification."""
    root = project.root.resolve()
    if (root / 'objdiff.json').exists():
        return False
    options = config.get('options', {})
    sha1 = config_sha1(config_path, config)
    image_path = inside(root, options.get('target_path', ''))
    if not sha1:
        sha1 = built_image_sha1(root, image_path)
    if not isinstance(sha1, str) or not re.fullmatch(r'[0-9a-fA-F]{40}', sha1):
        raise ForkError("automatic objdiff setup needs a SHA-1 in the splat config; check the project's ROM version")
    if not image_path.is_file() or digest(image_path) != sha1.lower():
        raise ForkError("automatic objdiff setup needs the exact ROM named by the splat config's SHA-1")
    original_base = inside(root, str(config_path.parent / options.get('base_path', '.')))
    if original_base != root:
        raise ForkError("automatic objdiff setup needs the splat base_path to identify this checkout's root")
    from . import decompkit

    unbuilt = frozenset(decompkit.sources(root)) if decompkit.detect(root) else frozenset()
    try:
        units = plan(root, config, prefer=verified_build_folders(root, sha1), unbuilt=unbuilt)
    except ForkError as error:
        if ("compressed or overlay code segments" not in str(error)
                and "subsegment 'pad'" not in str(error)
                and "subsegment 'lib'" not in str(error)
                and "relative unit names without parent paths" not in str(error)
                and "numeric start and vram" not in str(error)):
            raise
        try:
            return verified_rebuild(project, config_path, config, image_path, sha1.lower(), log)
        except ForkError as rebuilt:
            if ('numeric start and vram' in str(error) or "subsegment 'lib'" in str(error)
                    or 'exactly one ELF' not in str(rebuilt)):
                raise
            units = plan(root, config, independent=True, prefer=verified_build_folders(root, sha1), unbuilt=unbuilt)
    configured_elf = inside(root, options.get('elf_path', 'build/project.elf'))
    candidates = ([configured_elf] if configured_elf.is_file()
                  else list(inside(root, 'build').rglob('*.elf')) or sorted(root.glob('*.elf')))  # (a link in the root)
    # Prefer a complete matching image; original disassembly addresses override an incomplete build below.
    matching = [elf for elf in candidates if any(p.is_file() and digest(p) == sha1.lower()
                                                  for p in (elf.with_suffix('.z64'), elf.with_suffix('.bin'),
                                                            elf.with_suffix('.exe')))]
    if len(matching) == 1:
        candidates = matching
    elif len(candidates) == 1:
        log('The source rebuild is incomplete; deriving and verifying references independently from the original image.')
    elif not candidates:
        # (no linked ELF: the project's build does not link yet, or links nothing; every reference is still derived
        # from the original image and verified against it, and each compiled object stays the unit's candidate)
        log('Deriving references directly from the original image; no linked build is needed for them.')
    else:
        raise ForkError("automatic objdiff setup needs one linked ELF beside a rebuilt image with the original SHA-1")
    try:
        definitions = symbols(candidates[0]) if candidates else {}
    except ELFError:
        raise ForkError('automatic objdiff setup needs a readable linked ELF for unresolved symbols') from None
    for symbol, address in (decompkit.catalogue(root) if unbuilt else {}).items():
        definitions.setdefault(symbol, address)  # (a Decompkit project's names for its functions, with no linked ELF)
    if True:  # (the project's own symbol lists give addresses with no linked ELF, and for names the ELF lacks, e.g. a
        # bss symbol its C declares extern but a reference unit's asm still uses; ELF addresses win)
        listed = options.get('symbol_addrs_path') or []
        files = [inside(original_base, v) for v in (listed if isinstance(listed, list) else [listed])]
        files += [root / name for name in ('undefined_syms.txt', 'undefined_syms_auto.txt', 'undefined_funcs.txt',
                                          'undefined_funcs_auto.txt')]
        for path in files:
            if path.is_file():
                for symbol, value in re.findall(r'^\s*([A-Za-z_.$][\w.$]*)\s*=\s*(0x[0-9A-Fa-f]+)\s*;',
                                                path.read_text(encoding='utf-8', errors='replace'), re.M):
                    definitions.setdefault(symbol, int(value, 16))
    tid, assembler_name, linker_name = console.reference_tools
    directory = toolchains.require(tid)
    def executable(name):
        for path in (directory / name, directory / (name + '.exe'), directory / 'bin' / name,
                     directory / 'bin' / (name + '.exe')):
            if path.is_file():
                return str(path)
        raise ForkError(f"the installed reference tool is missing {name}; reinstall {tid} in Compilers & tools")
    assembler, linker = executable(assembler_name), executable(linker_name)
    parent = inside(root, STATE)
    parent.mkdir(exist_ok=True)
    destination = inside(root, STATE + '/objdiff-references')
    if destination.exists():
        raise ForkError("existing automatic reference files were retained; restore their objdiff.json or set up manually")
    with tempfile.TemporaryDirectory(prefix='reference-stage-', dir=parent) as temporary:
        work = Path(temporary)
        split = copy.deepcopy(config)
        opts = split['options']
        for key in ('symbol_addrs_path', 'reloc_addrs_path'):
            if key in opts:
                values = opts[key]
                opts[key] = [str(inside(original_base, value)) for value in values] if isinstance(values, list) else str(
                    inside(original_base, values))
        opts.update(base_path=str(root), target_path=str(image_path), asm_path=str(work / 'asm'),
                    generated_asm_macros_directory=str(work / 'include'),
                    data_path=str(work / 'asm/data'), nonmatchings_path=str(work / 'asm/nonmatchings'),
                    matchings_path=str(work / 'asm/matchings'), cache_path=str(work / '.splache'),
                    src_path=str(work / 'src'), asset_path=str(work / 'assets'), build_path=str(work / 'objects'),
                    ld_script_path=str(work / 'reference.ld'), elf_path=str(work / 'reference.elf'),
                    undefined_funcs_auto_path=str(work / 'undefined_funcs.txt'),
                    undefined_syms_auto_path=str(work / 'undefined_syms.txt'))
        if opts.get('generate_asm_macros_files') is False and opts.get('asm_inc_header') == '':
            # (a project whose own assembly includes its macros by the preprocessor: the reference assembly
            # is assembled directly, so it brings splat's macros and includes them itself)
            opts['generate_asm_macros_files'] = True
            opts['asm_inc_header'] = '.include "macro.inc"\n\n'
        if opts.get('add_set_gp_64') is False:
            opts['add_set_gp_64'] = True  # (the project assembles with -mips3; GNU as would split `sd` into two `sw`)
        # Splat also emits headers and optional partial-link files. A reference split must not rewrite
        # the project's headers, cache, or linker metadata while another build uses them.
        for key, value in {'ld_symbol_header_path': 'include/ld_symbols.h',
                           'elf_section_list_path': 'elf_sections.txt',
                           'ld_partial_scripts_path': 'partial-scripts',
                           'ld_partial_build_segments_path': 'partial-objects'}.items():
            if opts.get(key) is not None:
                opts[key] = str(work / value)
        for segment in split['segments']:
            if not isinstance(segment, dict):
                continue
            for entry in segment.get('subsegments', []):
                if isinstance(entry, dict) and entry.get('type') in ('.data', '.rodata', '.rdata'):
                    entry['type'] = 'rodata' if entry['type'] == '.rdata' else entry['type'][1:]
                if not isinstance(entry, list):
                    continue
                if entry[1] in ('c', 'cpp'):
                    entry[1] = 'asm'
                elif entry[1] in ('.data', '.rodata', '.bss'):
                    entry[1] = entry[1][1:]
                elif entry[1] in ('.rdata', 'rdata'):
                    entry[1] = 'rodata'
        private_config = work / 'config.yaml'
        private_config.write_text(yaml.safe_dump(split, sort_keys=False), encoding='utf-8')
        log('Generating ROM-derived objdiff reference assembly…')
        # (the project's own environment first: its splat extensions are written for the splat it pins)
        run([console_python(str(project._project_python() or sys.executable)), '-m', 'splat', 'split', str(private_config)],
            root, log)
        if non_ascii_strings(work / 'asm'):
            # Splat guessed strings in a game text encoding it was not told about and wrote them as text the
            # assembler would encode differently. The bytes are what is verified, so keep them as words.
            log('The reference assembly decodes non-ASCII strings; splitting again without string guessing.')
            shutil.rmtree(work / '.splache', ignore_errors=True)  # (else splat skips what it thinks unchanged)
            opts.update(rodata_string_guesser_level=0, data_string_guesser_level=0)
            private_config.write_text(yaml.safe_dump(split, sort_keys=False), encoding='utf-8')
            run([console_python(str(project._project_python() or sys.executable)), '-m', 'splat', 'split',
                 str(private_config)], root, log)
        linked_definitions = dict(definitions)
        definitions.update(reference_symbols(work))
        entries = []
        image = image_path.read_bytes()
        for index, unit in enumerate(units, 1):
            log(f'Verifying objdiff reference {index}/{len(units)}: {unit["name"]}')
            target = assemble(root, work, unit, definitions, image, assembler, linker, console.as_flags, log)
            if target is None:
                continue
            entry = {'name': unit['source'].relative_to(root).with_suffix('').as_posix() if unit['source'] else 'asm/' + unit['name'],
                     'target_path': (destination / target.relative_to(work)).relative_to(root).as_posix()}
            if unit['source']:
                entry.update(base_path=unit['base'].relative_to(root).as_posix(),
                             metadata={'source_path': unit['source'].relative_to(root).as_posix()})
                mappings = source_symbol_mappings(target, unit['base'], linked_definitions, unit['vram'])
                if mappings:
                    entry['symbol_mappings'] = mappings
            entries.append(entry)
        pending = work / 'objdiff.json'
        pending.write_text(json.dumps({'custom_make': 'ninja' if not (root / 'Makefile').exists() and (root / 'build.ninja').exists() else 'make', 'build_target': False, 'build_base': True,
                                       'units': entries,
                                       'coverage_notes': ([] if matching else [
                                           'The source rebuild has not passed the whole-image checksum. Function '
                                           'progress uses independently byte-verified original sections.']) + ([
                                           'These units have source but no object: their compiler does not run on '
                                           'this computer (' + ', '.join(sorted(u['name'] for u in units if u.get('unbuilt')))
                                           + ').'] if any(u.get('unbuilt') for u in units) else []) + binary_code_coverage(config)},
                                      indent=2) + '\n', encoding='utf-8')
        # All outputs stay private to the project. Never overwrite a hand-written configuration or expected/.
        if (root / 'objdiff.json').exists():
            raise ForkError("objdiff.json appeared during setup; the existing configuration was retained")
        try:
            shutil.move(str(work), destination)
            # A same-filesystem link publishes the fully written file atomically, without overwriting
            # anything another setup or the user created meanwhile. Unsupported filesystems fail closed.
            os.link(destination / 'objdiff.json', root / 'objdiff.json')
        except OSError:
            shutil.rmtree(destination, ignore_errors=True)
            raise
    log(f'Generated objdiff.json with {len(entries)} verified ROM-derived reference units.')
    return True
