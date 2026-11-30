"""An exported build.py runs without decompdecomp: its standalone helpers stay equal to the code they stand in for."""
import importlib.util
import io
import json
import struct
import sys
import tarfile
from pathlib import Path

import pytest
from elftools.elf.elffile import ELFFile

from decompnet import toolchains
from decompnet.consoles.n64 import N64
from decompnet.elfobj import _read_function_symbols
from decompnet.project import compiler_for
from decompnet.rom import export as rom_export
from decompnet.rom.export import remove_shadowed_bss, standalone_requirements, standalone_tools
from decompnet.rom.symbols import AUTO_NAME


def standalone(tmp_path, monkeypatch, build=None):
    """build.py as a machine without decompdecomp loads it."""
    script = tmp_path / 'build.py'
    script.write_text(Path(rom_export.__file__).with_name('export_build.py').read_text())
    (tmp_path / 'build.json').write_text(json.dumps(build or {'platform': 'n64', 'big_endian': True,
                                                               'compiler': {'toolchain': 'gcc-2.7.2-kmc'}}))
    monkeypatch.setenv('DECOMP_STANDALONE', '1')
    spec = importlib.util.spec_from_file_location('standalone_export_builder', script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert not module.HAVE_DECOMPNET
    return module


def test_n64_assembly_fixes_match_the_console(tmp_path, monkeypatch):
    module = standalone(tmp_path, monkeypatch)
    text = '\n'.join([
        'glabel func_80001000',
        '    /* 1000 80001000 0411FFFF */  bgezal     $s0, .L80001000',   # link branch reading the link register
        '    /* 1004 80001004 03E0F809 */  jalr       $ra, $ra',            # self-linking jalr
        '    /* 1008 80001008 4A000000 */  vmaddaz.xyzw ACC, $vf0, $vf0',   # coprocessor 2
        '    /* 100C 8000100C CC000000 */  pref       0x0, 0x0($zero)',
        '    /* 1010 80001010 3C048002 */  lui        $a0, %hi(D_80020000 + 0x18000)',
        '    /* 1014 80001014 24848000 */  addiu      $a0, $a0, %lo(D_80020000 + (0x18000 & 0xFFFF))',
        '    /* 1018 80001018 03E00008 */  jr         $ra',
        '    /* 101C 8000101C 00000000 */   nop',
        'dlabel D_80001020',
        '    /* 1020 80001020 3FF0000000000000 */ .double 1.0',
        '',
    ])
    assert module.standalone_export_asm(text, True, 'n64') == N64.export_asm(text)
    loop = '\n'.join([
        '    /* 2000 80002000 24A50010 */  addiu      $a1, $a1, %lo(D_80030000 + (0x10 & 0xFFFF))',
        '    /* 2004 80002004 00000000 */  nop',
        '    /* 2008 80002008 1480FFFD */  bnez       $a0, .L80002000',
        '    /* 200C 8000200C 3C058003 */   lui       $a1, %hi(D_80030000 + 0x10)',
        '',
    ])
    assert module.standalone_export_asm(loop, True, 'n64') == N64.export_asm(loop)


def _mips_object(code: bytes, symbols: list[tuple], relocations: list[tuple[int, int, int]] = ()) -> bytes:
    """A big-endian ELF32 MIPS relocatable: one .text, (name, value, size, st_info[, st_shndx]) symbols and
    (offset, symbol index, type) REL relocations against .text."""
    shstrtab = b'\0.text\0.symtab\0.strtab\0.shstrtab\0.rel.text\0'
    strtab = b'\0' + b''.join(row[0].encode() + b'\0' for row in symbols)
    entries, at = [bytes(16)], 1
    for name, value, size, info, *shndx in symbols:
        entries.append(struct.pack('>IIIBBH', at, value, size, info, 0, shndx[0] if shndx else 1))
        at += len(name) + 1
    symtab = b''.join(entries)
    rel = b''.join(struct.pack('>II', offset, index << 8 | kind) for offset, index, kind in relocations)
    body = bytearray(52)
    offsets = []
    for blob in (code, symtab, strtab, shstrtab, rel):
        body += bytes(-len(body) % 4)
        offsets.append(len(body))
        body += blob
    body += bytes(-len(body) % 4)
    shoff = len(body)
    sections = [bytes(40),
                struct.pack('>10I', 1, 1, 6, 0, offsets[0], len(code), 0, 0, 4, 0),
                struct.pack('>10I', 7, 2, 0, 0, offsets[1], len(symtab), 3, 1, 4, 16),
                struct.pack('>10I', 15, 3, 0, 0, offsets[2], len(strtab), 0, 0, 1, 0),
                struct.pack('>10I', 23, 3, 0, 0, offsets[3], len(shstrtab), 0, 0, 1, 0),
                struct.pack('>10I', 33, 9, 0, 0, offsets[4], len(rel), 2, 1, 4, 8)]
    header = b'\x7fELF\x01\x02\x01' + bytes(9) + struct.pack('>HHIIIIIHHHHHH', 1, 8, 1, 0, 0, shoff, 0x1000, 52, 0, 0,
                                                                    40, 6, 4)
    body[:52] = header
    return bytes(body) + b''.join(sections)


def test_function_spans_match_elfobj(tmp_path, monkeypatch):
    module = standalone(tmp_path, monkeypatch)
    jr, nop, word = b'\x03\xe0\x00\x08', bytes(4), b'\x24\x02\x00\x01'
    code = word + jr + nop + nop + nop + word + word + jr + nop + nop
    obj = _mips_object(code, [('first', 0, 0, 0x10), ('second', 20, 0, 0x10), ('sized', 4, 8, 0x12)])
    elf = ELFFile(io.BytesIO(obj))
    assert module.function_symbols(elf) == _read_function_symbols(elf)
    assert module.function_symbols(elf) == {'first': (1, 0, 4), 'sized': (1, 4, 8), 'second': (1, 20, 16)}


def test_startup_address_bindings_match_the_source_symbols(tmp_path, monkeypatch):
    from decompnet.arch.mips_source_symbols import bindings

    module = standalone(tmp_path, monkeypatch)
    words = [0x3C040000, 0x24840000, 0x0C000000, 0x00000000, 0x03E00008, 0x00000000]  # lui/addiu bss, jal, jr ra
    code = b''.join(w.to_bytes(4, 'big') for w in words)
    obj = _mips_object(code, [('entry', 0, len(code), 0x12), ('main_BSS_START', 0, 0, 0x10, 0),
                              ('later', 0, 0, 0x10, 0)],
                       [(0, 2, 5), (4, 2, 6), (8, 3, 4)])
    target_words = [0x3C048006, 0x24842E40, 0x0C001234, 0x00000000, 0x03E00008, 0x00000000]
    target = b''.join(w.to_bytes(4, 'big') for w in target_words)
    found = module.standalone_bindings(obj, 'entry', target, 0x80000400, lambda _: None, ignore_pc16=True)
    assert found == bindings(obj, 'entry', target, 0x80000400, lambda _: None, ignore_pc16=True)
    assert {row['name']: row['address'] for row in found} == {'main_BSS_START': 0x80062E40, 'later': 0x800048D0}
    changed = target[:12] + b'\x24\x02\x00\x01' + target[16:]  # a non-relocation bit differs: no guess
    assert module.standalone_bindings(obj, 'entry', changed, 0x80000400, lambda _: None) == []


def test_shadowed_bss_labels_match_the_export(tmp_path, monkeypatch):
    module = standalone(tmp_path, monkeypatch)
    for root in (tmp_path / 'ours', tmp_path / 'theirs'):
        (root / 'asm' / 'data').mkdir(parents=True)
        (root / 'asm' / 'nonmatchings').mkdir(parents=True)
        (root / 'asm' / 'data' / 'bss.s').write_text('dlabel func_80001000\n.space 4\ndlabel D_80002000\n.space 4\n')
        (root / 'asm' / 'nonmatchings' / 'f.s').write_text('glabel func_80001000\njr $ra\nnop\n')
    module.remove_shadowed_bss(tmp_path / 'ours', [{'name': 'func_80001000'}])
    remove_shadowed_bss(tmp_path / 'theirs', [{'name': 'func_80001000'}])
    ours = (tmp_path / 'ours' / 'asm' / 'data' / 'bss.s').read_text()
    assert ours == (tmp_path / 'theirs' / 'asm' / 'data' / 'bss.s').read_text()
    assert 'func_80001000' not in ours


def test_names_and_compiler_choice_match(tmp_path, monkeypatch):
    module = standalone(tmp_path, monkeypatch)
    assert module.AUTO_NAME.pattern == AUTO_NAME.pattern
    cfg = {'compiler': {'toolchain': 'gcc-2.7.2-kmc', 'flags': ['-O2'], 'timeout': 20},
           'compiler_ranges': [{'start': 0x80100000, 'end': 0x80200000, 'toolchain': 'gcc-2.7.2-kmc', 'flags': ['-O1']}],
           'function_compilers': {'4096:2147487744': {'vram': 0x80001000, 'toolchain': 'gcc-2.7.2-kmc', 'flags': ['-g']},
                                  'other': {'function': 'unplaced', 'vram': 0x80003000, 'toolchain': 'x', 'flags': []}}}
    for vram, fn in ((0x80001000, {'name': 'own', 'rom': 4096}), (0x80150000, {'name': 'ranged', 'rom': 9}),
                     (0x80003000, {'name': 'unplaced'}), (0x80009000, None), (None, None)):
        assert module.standalone_compiler_for(cfg, vram, fn) == compiler_for(cfg, vram, fn)


def test_compile_command_is_the_pinned_one(tmp_path, monkeypatch):
    build = {'platform': 'n64', 'big_endian': True, 'compiler': {'toolchain': 'gcc-2.7.2-kmc', 'timeout': 20}}
    build['tools'] = standalone_tools(build)
    module = standalone(tmp_path, monkeypatch, build)
    monkeypatch.setattr(module, 'standalone_tool', lambda tid: Path('/pinned') / tid)
    cfg = module.compiler_config(tmp_path, {'compiler': {'toolchain': 'gcc-2.7.2-kmc', 'flags': ['-O2']}})
    tc = toolchains.get('gcc-2.7.2-kmc')
    expected = [*tc.cc, '-O2', '-I{include}', '{src}', '-o', '{obj}']
    assert cfg.cmd == [a.replace('{tc}', '/pinned/gcc-2.7.2-kmc') for a in expected]
    assert module.pinned_flags('gcc-2.7.2-kmc') == list(tc.flags)
    monkeypatch.setattr(module, 'standalone_tool', lambda tid: Path('/pinned') / tid)
    assert module.binutils('ld').endswith('binutils-mips/mips-ps2-decompals-ld')


def test_export_pins_its_tools_and_requirements():
    tools = standalone_tools({'compiler': {'toolchain': 'gcc-2.7.2-kmc'},
                              'compiler_ranges': [{'toolchain': 'gcc-2.6.3-psx'}], 'function_compilers': {}})
    assert set(tools) == {'gcc-2.7.2-kmc', 'binutils-mips'}  # (the PS1 compiler needs maspsx: not standalone)
    assert all(part['sha256'] and part['url'].startswith('https://') for t in tools.values() for part in t['parts'])
    requirements = standalone_requirements()
    assert 'pyelftools' in requirements and 'splat64[mips]' in requirements


@pytest.mark.parametrize('host,expected', [
    ('linux-x86_64', ['gcc-2.7.2-linux.tar.gz', 'binutils-2.6-linux.tar.gz']),
    ('macos-x86_64', ['gcc-2.7.2-mac.tar.gz', 'binutils-2.6-mac.tar.gz']),
    ('macos-arm64', ['gcc-2.7.2-mac.tar.gz', 'binutils-2.6-mac.tar.gz']),  # Rosetta
])
def test_tool_parts_for_each_host(tmp_path, monkeypatch, host, expected):
    module = standalone(tmp_path, monkeypatch)
    monkeypatch.setattr(module, 'host_platform', lambda: host)
    tools = standalone_tools({'compiler': {'toolchain': 'gcc-2.7.2-kmc'}})
    assert [p['url'].rsplit('/', 1)[-1] for p in module.tool_parts('gcc-2.7.2-kmc', tools['gcc-2.7.2-kmc'])] == expected
    binutils = module.tool_parts('binutils-mips', tools['binutils-mips'])
    assert len(binutils) == 1 and bool(binutils[0].get('build')) == host.startswith('macos')


def test_tool_parts_refuse_a_host_without_a_pin(tmp_path, monkeypatch):
    module = standalone(tmp_path, monkeypatch)
    monkeypatch.setattr(module, 'host_platform', lambda: 'windows-x86_64')
    tools = standalone_tools({'compiler': {'toolchain': 'gcc-2.7.2-kmc'}})
    with pytest.raises(SystemExit, match='no pinned build for windows-x86_64'):
        module.tool_parts('gcc-2.7.2-kmc', tools['gcc-2.7.2-kmc'])


def test_unpack_refuses_paths_outside_the_tool_folder(tmp_path, monkeypatch):
    module = standalone(tmp_path, monkeypatch)
    archive = tmp_path / 'evil.tar.gz'
    with tarfile.open(archive, 'w:gz') as t:
        info = tarfile.TarInfo('../escaped')
        info.size = 1
        t.addfile(info, io.BytesIO(b'x'))
    dest = tmp_path / 'tool'
    dest.mkdir()
    with pytest.raises(SystemExit, match='refusing'):
        module._unpack(archive, dest, None)
    assert not (tmp_path / 'escaped').exists()


def test_download_rejects_an_archive_that_is_not_the_pinned_one(tmp_path, monkeypatch):
    module = standalone(tmp_path, monkeypatch)
    source = tmp_path / 'served.tar.gz'
    source.write_bytes(b'not the pinned bytes')
    with pytest.raises(SystemExit, match="isn't the pinned archive"):
        module._download(source.as_uri(), '0' * 64, tmp_path / 'download.tar.gz')
    assert not (tmp_path / 'download.tar.gz').exists()


def test_matcher_commands_say_they_need_decompdecomp(tmp_path, monkeypatch):
    module = standalone(tmp_path, monkeypatch)
    with pytest.raises(SystemExit, match='needs decompdecomp'):
        module.check('func_80001000')
    with pytest.raises(SystemExit, match='needs decompdecomp'):
        module.compiler_config(tmp_path, {'compiler': {'cmd': ['cc', '{src}']}})


def test_standalone_build_script_parses_on_python_3_9():
    import ast

    source = Path(rom_export.__file__).with_name('export_build.py').read_text()
    ast.parse(source, feature_version=(3, 9))
    assert sys.version_info >= (3, 9)
