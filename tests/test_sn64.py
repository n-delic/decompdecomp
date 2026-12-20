"""The original SN pipeline feeds ELF objects to the ordinary MIPS judge."""
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from decompnet import toolchains
from decompnet.compiler import compile_source
from decompnet.consoles.n64 import N64, sn64
from decompnet.consoles.n64.sn64 import assembler_input, rounded_casts, untrapped_divisions
from decompnet.consoles.n64.sn64 import compile_source as sn_compile
from decompnet.elfobj import extract_function
from decompnet.project import compiler_config


@pytest.mark.parametrize('tid', ['sn-n64-281', 'sn-n64-272-0001', 'sn-n64-272-0001-as0004', 'sn-n64-272-0004', 'sn-n64-272-0006'])
def test_sn64_registered_as_full_n64_compiler(tid):
    tc = toolchains.get(tid)
    assert tid in [c.id for c in N64.compilers]
    assert tc.kind == 'compiler' and tc.arch == 'mips'
    assert tc.proprietary and tc.driver == 'consoles/n64/sn64.py'
    assert 'psyq-obj-parser' in tc.requires
    assert N64.m2c_target(tid) == 'mips-gcc'
    assert N64.up_front_guide(tid) == 'sn64'
    assert all(p['sha256'] for p in toolchains.get('psyq-obj-parser').parts)


def test_sn64_assembler_metadata_and_dos_lines():
    text = '.version "2.7"\n.type probe,@function\n.size probe,8\n.ent probe\nprobe:\n j $31\n nop\n.end probe\n'
    converted = assembler_input(text)
    assert '.version' not in converted and '.size' not in converted and '.type' not in converted
    assert '.ent probe\r\n' in converted and 'j $31\r\n' in converted
    assert '\n' not in converted.replace('\r\n', '')


def test_untrapped_divisions_writes_the_two_operand_instruction_and_its_move():
    text = ('\tdiv\t$2,$4,$5\n\tmfhi\t$3\n\tdivu\t$2,$4,$5\n\trem\t$6,$7,$8\n\tremu\t$9,$10,$11\n'
            '\tddivu\t$2,$4,$5\n\tdiv\t$0,$4,$5\n\tdiv.s\t$f0,$f2,$f4\n\tdivu\t$4,$5\n')
    assert untrapped_divisions(text) == (
        '\tdiv\t$4,$5\n\tmflo\t$2\n\tmfhi\t$3\n'     # a quotient and remainder pair keeps cc1's own mfhi
        '\tdivu\t$4,$5\n\tmflo\t$2\n'
        '\tdiv\t$7,$8\n\tmfhi\t$6\n'                   # a remainder comes from HI
        '\tdivu\t$10,$11\n\tmfhi\t$9\n'
        '\tddivu\t$4,$5\n\tmflo\t$2\n'
        '\tdiv\t$4,$5\n'                                  # (asn64 checks even `div $0,rs,rt`)
        '\tdiv.s\t$f0,$f2,$f4\n\tdivu\t$4,$5\n')          # float divisions and the bare form are left alone



@pytest.mark.parametrize('native_result', ['assembly', 'failure', 'missing'])
@pytest.mark.parametrize(('source_name', 'original', 'companion'), [
    ('candidate.c', 'cc1n64.exe', 'cc1-native'),
    ('candidate.cpp', 'cc1pln64.exe', 'cc1plus-native'),
])
def test_sn281_native_cc1_fallback(tmp_path, monkeypatch, native_result, source_name, original, companion):
    import hashlib

    cc = tmp_path / original
    cc.write_bytes(b'preserved compiler')
    native = tmp_path / companion
    native.touch()
    source = tmp_path / source_name
    assembly = tmp_path / 'candidate.sn.s'
    assembly.write_bytes(b'stale')
    runner = tmp_path / 'wibo'
    monkeypatch.setattr(sn64.sys, 'platform', 'darwin')
    monkeypatch.setattr(sn64.platform, 'machine', lambda: 'arm64')
    monkeypatch.setitem(sn64.NATIVE_FRONTENDS, original, (companion, hashlib.sha256(cc.read_bytes()).hexdigest()))
    calls = []

    def run(argv):
        calls.append(argv[:2])
        assert not assembly.exists()
        if argv[0] == runner or native_result == 'assembly':
            assembly.write_text('assembly')
        elif native_result == 'failure':
            assembly.write_text('partial')
            raise subprocess.CalledProcessError(125, argv)

    sn64.compile_assembly(cc, runner, source, assembly, ['-quiet'], run)
    expected = [[native, cc]]
    if native_result != 'assembly':
        expected.append([runner, cc])
    assert calls == expected
    assert assembly.read_text() == 'assembly'
    other = '.c' if source.suffix == '.cpp' else '.cpp'
    assert sn64.native_cc1(cc, source.with_suffix(other)) is None
    cc.write_bytes(b'another SN release')
    assert sn64.native_cc1(cc, source) is None


@pytest.mark.parametrize('native_result', ['object', 'failure', 'missing', 'invalid'])
def test_asn278_native_fallback(tmp_path, monkeypatch, native_result):
    import hashlib

    assembler = tmp_path / 'asn64.exe'
    assembler.write_bytes(b'preserved assembler')
    native = tmp_path / 'asn64-native'
    native.touch()
    runner = tmp_path / 'wibo'
    assembly, obj = tmp_path / 'candidate.s', tmp_path / 'candidate.obj'
    obj.write_bytes(b'stale')
    monkeypatch.setattr(sn64.sys, 'platform', 'darwin')
    monkeypatch.setattr(sn64.platform, 'machine', lambda: 'arm64')
    monkeypatch.setattr(sn64, 'ASN278_SHA256', hashlib.sha256(assembler.read_bytes()).hexdigest())
    calls = []

    def run(argv):
        calls.append(argv[:2])
        assert not obj.exists()
        if argv[0] == runner or native_result == 'object':
            obj.write_bytes(b'LNK\x02object')
        elif native_result != 'missing':
            obj.write_bytes(b'partial')
            if native_result == 'failure':
                raise subprocess.CalledProcessError(125, argv)

    sn64.assemble(assembler, runner, assembly, obj, tmp_path, run)
    expected = [[native, assembler]]
    if native_result != 'object':
        expected.append([runner, assembler])
    assert calls == expected
    assert obj.read_bytes() == b'LNK\x02object'


@pytest.mark.parametrize('native_result', ['output', 'empty', 'failure', 'missing'])
def test_cpp281_native_fallback(tmp_path, monkeypatch, native_result):
    import hashlib

    cpp = tmp_path / 'cppn64.exe'
    cpp.write_bytes(b'preserved preprocessor')
    native = tmp_path / 'cppn64-native'
    native.touch()
    runner = tmp_path / 'wibo'
    output = tmp_path / 'candidate.i'
    output.write_bytes(b'stale')
    monkeypatch.setattr(sn64.sys, 'platform', 'darwin')
    monkeypatch.setattr(sn64.platform, 'machine', lambda: 'arm64')
    monkeypatch.setattr(sn64, 'CPP281_SHA256', hashlib.sha256(cpp.read_bytes()).hexdigest())
    calls = []

    def run(argv):
        calls.append(argv[:2])
        assert not output.exists()
        if argv[0] == runner or native_result == 'output':
            output.write_bytes(b'int n;\r\n')
        elif native_result == 'empty':
            output.touch()
        elif native_result == 'failure':
            output.write_bytes(b'partial')
            raise subprocess.CalledProcessError(125, argv)

    sn64.preprocess(cpp, runner, output, ['-P'], run)
    expected = [[native, cpp]]
    if native_result in ('failure', 'missing'):
        expected.append([runner, cpp])
    assert calls == expected
    assert output.read_bytes() == (b'' if native_result == 'empty' else b'int n;\r\n')


@pytest.mark.parametrize(('original', 'companion', 'digest', 'source'), [
    ('cc1n64.exe', 'cc1-native', 'f19bab2b617b50ab949e437284f3e2a6b19fe69e6f2e9d54b2994e801bbb5179', 'func.c'),
    ('cc1pln64.exe', 'cc1plus-native', '2af528d5351819421e3286550f89cc01c6a8b9d734765c831ed670e27d58974a', 'func.cpp'),
    ('cppn64.exe', 'cppn64-native', 'fbf093aef34cb064efab32ab7c1e897f5dc025bac0b6f95456f949f1316a36b7', 'func.c'),
    ('asn64.exe', 'asn64-native', 'bd3a745f4c6948ce2f1637b07c9bef52ae072b1b22db59f973ea3f89e767bc55', 'func.s'),
    ('cc1n64.exe', 'cc1-native', '17b0d9dc6a80b2aaec90f912bb442321ec8bc5cecaf7071f5bd187e1d6525d49', 'func.c'),
    ('asn64.exe', 'asn64-native', '1e04e1195f6504fe711c3db67ad94eb50d47f2a0f21e87dbbe20cbac4d83db39', 'func.s'),
    ('cc1n64.exe', 'cc1-native', 'b214ac010442ce04d00f6b7dd854a8f057b71a8d1c4348b8a65b0c5b9903b1c6', 'func.c'),
    ('cc1pln64.exe', 'cc1plus-native', 'b6ddeb966b6df90e9f7ed67f06c7ff338cd3ed87eed7c2a621c1f762cd6b5398', 'func.cpp'),
    ('cppn64.exe', 'cppn64-native', 'c319b3e5e31496df543d4b9f2e698e1a772cb576640afbff233df18167098904', 'func.c'),
    ('asn64.exe', 'asn64-native', 'fa347c452077ad88e4a89e8a25eda60a464750622f4098032cf30242f978e693', 'func.s'),
])
def test_sn272_selects_its_native_tools(tmp_path, monkeypatch, original, companion, digest, source):
    pe = tmp_path / original
    pe.touch()
    native = tmp_path / companion
    native.touch()
    runner = tmp_path / 'wibo'
    output = tmp_path / 'output'
    monkeypatch.setattr(sn64.sys, 'platform', 'darwin')
    monkeypatch.setattr(sn64.platform, 'machine', lambda: 'arm64')
    monkeypatch.setattr(sn64.hashlib, 'sha256', lambda _: SimpleNamespace(hexdigest=lambda: digest))
    calls = []

    def run(argv):
        calls.append(argv[:2])
        output.write_bytes(b'LNK\x02object')

    input_path = tmp_path / source
    if original == 'cppn64.exe':
        sn64.preprocess(pe, runner, output, [], run)
    elif original == 'asn64.exe':
        sn64.assemble(pe, runner, input_path, output, tmp_path, run)
    else:
        sn64.compile_assembly(pe, runner, input_path, output, [], run)
    assert calls == [[native, pe]]


def test_a_pack_without_companions_uses_another_installed_packs_for_the_same_tools(tmp_path, monkeypatch):
    """sn-n64-272-0001-as0004 holds 0001's frontends and 0004's assembler (as asn64-0004.exe) with no native tools of
    its own: it borrows the ones beside the identical files in other installed packs, and nothing else."""
    monkeypatch.setattr(sn64.sys, 'platform', 'darwin')
    monkeypatch.setattr(sn64.platform, 'machine', lambda: 'arm64')
    root = tmp_path / 'toolchains'
    def pack(name, files):
        folder = root / name
        folder.mkdir(parents=True)
        (folder / sn64.TOOLCHAIN_MANIFEST).write_text('{}')
        for file, content in files.items():
            (folder / file).write_bytes(content)
        return folder
    combined = pack('sn-n64-272-0001-as0004', {'cc1n64.exe': b'cc1 0001', 'cppn64.exe': b'cpp 0001',
                                               'asn64-0004.exe': b'asn 0004'})
    p0001 = pack('sn-n64-272-0001', {'cc1n64.exe': b'cc1 0001', 'cc1-native': b'', 'cppn64.exe': b'cpp 0001'})
    p0004 = pack('sn-n64-272-0004', {'asn64.exe': b'asn 0004', 'asn64-native': b''})
    pack('sn-n64-272-0006', {'cc1n64.exe': b'cc1 0006', 'cc1-native': b'', 'asn64.exe': b'asn 0006',
                             'asn64-native': b'', 'cppn64.exe': b'cpp 0001'})  # (no cppn64-native)
    digest = lambda data: __import__('hashlib').sha256(data).hexdigest()
    cc1, cpp, asn = (digest(b'cc1 0001'), digest(b'cpp 0001'), digest(b'asn 0004'))

    assert sn64.native_tool(combined / 'cc1n64.exe', 'cc1-native', cc1) == p0001 / 'cc1-native'
    assert sn64.native_tool(combined / 'asn64-0004.exe', 'asn64-native', asn) == p0004 / 'asn64-native'
    # Two packs hold the same cpp, and neither has a native one beside it: wibo runs it.
    assert sn64.native_tool(combined / 'cppn64.exe', 'cppn64-native', cpp) is None
    # A preserved tool whose digest isn't one the companions were made for never borrows.
    assert sn64.native_tool(combined / 'cc1n64.exe', 'cc1-native', digest(b'other')) is None
    # Nor does one outside an installed pack (a project's own copy of the tools).
    loose = tmp_path / 'loose';loose.mkdir();(loose / 'cc1n64.exe').write_bytes(b'cc1 0001')
    assert sn64.native_tool(loose / 'cc1n64.exe', 'cc1-native', cc1) is None
    # Off an Apple Silicon Mac, wibo runs the original as before.
    monkeypatch.setattr(sn64.platform, 'machine', lambda: 'x86_64')
    assert sn64.native_tool(combined / 'cc1n64.exe', 'cc1-native', cc1) is None


def test_sn64_pipeline_order_and_failed_steps(tmp_path, monkeypatch):
    tools = {key: tmp_path / key for key in ['cc', 'cpp', 'assembler', 'converter', 'runner']}
    for tool in tools.values():
        tool.touch()
    src, out, inc = tmp_path / 'src/code_80132004/func_801382A0.c', tmp_path / 'build/src/code_80132004/func_801382A0.o', tmp_path / 'include'
    src.parent.mkdir(parents=True)
    out.parent.mkdir(parents=True)
    src.write_text('int probe(void){return 0;}')
    seen = []
    def run(argv, **kwargs):
        seen.append(argv)
        assert kwargs['check'] and kwargs['timeout'] == 30
        output = Path(argv[argv.index('-o') + 1])
        output.write_bytes(b'\x7fELF\x01\x02' if argv[0] == str(tools['converter']) else b'.text\n')
        return SimpleNamespace(returncode=0)
    monkeypatch.setattr(subprocess, 'run', run)
    monkeypatch.chdir(tmp_path)
    sn_compile(**tools, source=src.relative_to(tmp_path), output=out.relative_to(tmp_path),
               include=Path('include'), flags=['-O2', '-DTEST=1'])
    assert seen[0][-3:] == [str(src), '-o', str(out.with_suffix('.sn.i'))]
    assert seen[2][-5:] == ['-I', str(inc), '-o', str(out.with_suffix('.sn.obj')), str(out.with_suffix('.sn.s'))]
    assert '-I' + str(inc) in seen[0]
    assert [Path(a[1]).name if a[0] == str(tools['runner']) else Path(a[0]).name for a in seen] == ['cpp', 'cc', 'assembler', 'converter']
    assert '-DTEST=1' in seen[0] and '-DTEST=1' not in seen[1]
    assert seen[-1][-2:] == ['-b', '-n']
    def fail(*args, **kwargs):
        raise subprocess.CalledProcessError(1, args[0])
    monkeypatch.setattr(subprocess, 'run', fail)
    with pytest.raises(subprocess.CalledProcessError):
        sn_compile(**tools, source=src, output=out, include=inc, flags=[])


@pytest.mark.parametrize('tid', ['sn-n64-281', 'sn-n64-272-0001', 'sn-n64-272-0001-as0004', 'sn-n64-272-0004', 'sn-n64-272-0006'])
def test_original_sn64_compiles_and_preserves_relocations(tmp_path, tid):
    required = [tid, 'wibo', 'psyq-obj-parser']
    if any(toolchains.installed(t) is None for t in required):
        pytest.skip('needs accepted local SN64 compilers, wibo and the pinned converter')
    if not all((toolchains.require(tid) / name).is_file() for name in ['cc1n64.exe', 'cppn64.exe', 'asn64.exe']):
        pytest.skip('older compiler-only pack needs reinstalling with its preprocessor and assembler')
    cfg = compiler_config(tmp_path, {'compiler': {'toolchain': tid}})
    assert '{driver}' not in cfg.cmd and (any('sn64.py' in arg for arg in cfg.cmd) or cfg.cmd[1:2] == ['sn64'])
    result = compile_source(cfg, '', 'int probe(int a,int b){return a+b;}')
    assert result.ok, result.log
    fn = extract_function(result.obj, 'probe')
    assert fn.code == bytes.fromhex('03e0000800851021')
    result = compile_source(cfg, '', 'extern int target(int); extern int value; int probe(int x){return target(x)+value;}')
    assert result.ok, result.log
    fn = extract_function(result.obj, 'probe')
    assert {'target', 'value'} <= {r.symbol for r in fn.relocs}
    result = compile_source(cfg, '', 'float probe(float x){return x*1.25f;}')
    assert result.ok, result.log
    assert extract_function(result.obj, 'probe').code


@pytest.mark.parametrize('tid', ['sn-n64-281', 'sn-n64-272-0001', 'sn-n64-272-0001-as0004', 'sn-n64-272-0004', 'sn-n64-272-0006'])
def test_original_sn64_supports_export_style_relative_builds(tmp_path, tid):
    from decompnet.compiler import run_in

    if any(toolchains.installed(t) is None for t in [tid, 'wibo', 'psyq-obj-parser']):
        pytest.skip('needs accepted local SN64 compilers, wibo and the pinned converter')
    if not all((toolchains.require(tid) / name).is_file() for name in ['cc1n64.exe', 'cppn64.exe', 'asn64.exe']):
        pytest.skip('older compiler-only pack needs reinstalling with its preprocessor and assembler')
    cfg = compiler_config(tmp_path, {'compiler': {'toolchain': tid}})
    (tmp_path / 'include').mkdir()
    (tmp_path / 'include/probe.h').write_text('#define VALUE 3\n')
    (tmp_path / 'src/code_80132004').mkdir(parents=True)
    (tmp_path / 'build/src/code_80132004').mkdir(parents=True)
    (tmp_path / 'src/code_80132004/func_801382A0.c').write_text('#include "probe.h"\nint probe(int x){return x+VALUE;}\n')
    subst = {'{src}': 'src/code_80132004/func_801382A0.c', '{obj}': 'build/src/code_80132004/func_801382A0.o', '{include}': 'include'}
    result = run_in(cfg, tmp_path, [subst.get(arg, arg) for arg in cfg.cmd],
                    inputs=['src/code_80132004/func_801382A0.c', 'include/probe.h'], outputs=['build/src/code_80132004/func_801382A0.o'])
    assert result.returncode == 0, result.stderr
    fn = extract_function((tmp_path / 'build/src/code_80132004/func_801382A0.o').read_bytes(), 'probe')
    assert fn.code == bytes.fromhex('03e0000824820003')


def test_sn64_uses_gcc_flag_search_and_permuter_weights():
    from decompnet.app.engine.compilers import CompilerMixin
    from decompnet.app.permute import weight_family
    for tid in ['sn-n64-281', 'sn-n64-272-0001', 'sn-n64-272-0001-as0004', 'sn-n64-272-0004', 'sn-n64-272-0006']:
        assert weight_family({'compiler': {'toolchain': tid}}, None, False) == 'gcc'
        assert ['-O2', '-g3'] in CompilerMixin.debug_flag_variants(tid, ['-O2'])


def test_pinned_converter_build_uses_bounded_source_only_command(tmp_path, monkeypatch):
    calls = []
    source = tmp_path / 'source/pcsx/src/supportpsx/psyq-obj.cc'
    source.parent.mkdir(parents=True)
    source.write_text('        {".data", ELFIO::SHF_ALLOC | ELFIO::SHF_WRITE},')
    def build(argv, **kwargs):
        calls.append((argv, kwargs))
        (tmp_path / 'psyq-obj-parser').touch()
        return SimpleNamespace(returncode=0, stdout='', stderr='')
    monkeypatch.setattr(subprocess, 'run', build)
    toolchains._build_psyq_parser(tmp_path, False, lambda *_: None)
    argv, options = calls[0]
    assert options['timeout'] == 300 and options['cwd'] == tmp_path
    assert '-std=c++20' in argv and '-lz' in argv
    assert all('source/pcsx/' in arg for arg in argv if arg.endswith('.cc'))
    assert '{".ctors", ELFIO::SHF_ALLOC | ELFIO::SHF_WRITE}' in source.read_text()
    assert '{".dtors", ELFIO::SHF_ALLOC | ELFIO::SHF_WRITE}' in source.read_text()


def test_converter_recipe_update_marks_old_install_for_reinstall():
    from dataclasses import replace

    converter = toolchains.get('psyq-obj-parser')
    old = replace(converter, build_revision='')
    manifest = {'fingerprint': toolchains.fingerprint(old)}
    assert toolchains.changed(converter.id, manifest)


def test_converter_build_rejects_unexpected_source(tmp_path):
    source = tmp_path / 'source/pcsx/src/supportpsx/psyq-obj.cc'
    source.parent.mkdir(parents=True)
    source.write_text('unexpected source')
    with pytest.raises(toolchains.ToolchainError, match='section table changed'):
        toolchains._build_psyq_parser(tmp_path, False, lambda *_: None)


def test_converter_preserves_cpp_constructor_and_destructor_tables(tmp_path):
    from elftools.elf.elffile import ELFFile

    source = toolchains.path('psyq-obj-parser') / 'source'
    compiler = toolchains.path('sn-n64-272-0006')
    runner = toolchains.path('wibo') / 'wibo'
    if not source.is_dir() or not (compiler / 'cc1pln64.exe').is_file() or not runner.is_file():
        pytest.skip('needs the pinned converter source and accepted SN64 C++ compiler')
    shutil.copytree(source, tmp_path / 'source')
    toolchains._build_psyq_parser(tmp_path, False, lambda *_: None)
    src, obj = tmp_path / 'global.cpp', tmp_path / 'global.o'
    src.write_text('class Count { public: int n; Count(); ~Count(); }; '
                   'Count::Count() { n=1; } Count::~Count() { n=0; } Count global;')
    sn_compile(compiler / 'cc1pln64.exe', compiler / 'cppn64.exe', compiler / 'asn64.exe',
               tmp_path / 'psyq-obj-parser', runner, src, obj, tmp_path,
               ['-G0', '-mips3', '-O2', '-mgas', '-meb', '-mhard-float'])
    with obj.open('rb') as file:
        elf = ELFFile(file)
        for name in ('.ctors', '.dtors'):
            section = elf.get_section_by_name(name)
            relocation = elf.get_section_by_name('.rel' + name)
            assert section is not None and section['sh_type'] == 'SHT_PROGBITS'
            assert section['sh_flags'] & 3 == 3 and len(section.data()) == 4
            assert relocation is not None and relocation.num_relocations() == 1
            assert next(relocation.iter_relocations())['r_info_type'] == 2  # R_MIPS_32


def test_n64_export_preserves_out_of_isa_pref_word():
    text = '    /* 0010 80001000 CCB0F043 */ pref 0x10,-0xFBD($a1)\n'
    assert '.word 0xCCB0F043' in N64.export_asm(text)
    assert N64.export_asm('jr $ra\n') == 'jr $ra\n'


def test_sn64_driver_and_all_tools_are_staged_for_wsl(tmp_path, monkeypatch):
    from decompnet import wsl
    monkeypatch.setattr(toolchains, 'current_platform', lambda: 'windows-x86_64')
    monkeypatch.setattr(wsl, 'wanted', lambda: True)
    monkeypatch.setattr(wsl, 'status', lambda: (True, 'ready'))
    directories = (tmp_path / 'compiler', tmp_path / 'runner', tmp_path / 'converter')
    monkeypatch.setattr(toolchains, 'runtime_dirs', lambda _: directories)
    seen = []
    def prepare(paths, skip=None):
        seen.extend(paths)
        return tuple('/tools/' + p.name for p in paths)
    monkeypatch.setattr(wsl, 'prepare_tools', prepare)
    cfg = compiler_config(tmp_path, {'compiler': {'toolchain': 'sn-n64-281'}})
    assert cfg.wsl
    assert seen[:3] == list(directories)
    assert seen[-1].name == 'n64'
    assert '/tools/n64/sn64.py' in cfg.cmd
    assert '/tools/compiler/cc1n64.exe' in cfg.cmd
    assert '/tools/converter/psyq-obj-parser' in cfg.cmd
    assert '{driver}' not in cfg.cmd


def test_sn64_readonly_sections_keep_jump_table_data_and_symbol_names():
    asm = '.section .rodata\n.rodata\n.section ".rodata", "a"\njtbl:\n.word .L1\n.text\n.L1:\nj $31\nnop\n# .rodata is data, not an identifier replacement\n'
    converted = assembler_input(asm)
    assert '.section .rdata' in converted and '\r\n.rdata\r\n' in converted
    assert '.word .L1' in converted and 'jtbl:' in converted and '.L1:' in converted
    assert '# .rodata' in converted


def test_gcc_sn_switch_readonly_object_converts(tmp_path):
    tid = 'gcc-2.8.1-pm-sn-as'
    if any(toolchains.installed(t) is None for t in [tid, 'wibo', 'psyq-obj-parser']):
        pytest.skip('needs installed GCC/SN pipeline')
    cfg = compiler_config(tmp_path, {'compiler':{'toolchain':tid}})
    cases = ' '.join(f'case {i}: return call({i*7+3});' for i in range(10))
    result = compile_source(cfg, '', 'extern int call(int); int probe(int x){switch(x){'+cases+' default:return 0;}}')
    assert result.ok, result.log
    fn = extract_function(result.obj, 'probe')
    assert fn.code
    assert any(r.symbol == 'call' for r in fn.relocs)


def test_sn_0001_with_0004_assembler_reuses_the_pinned_downloads():
    """The pairing downloads nothing new: 0001's archive and 0004's assembler, each under its pinned checksum."""
    pair = toolchains.get('sn-n64-272-0001-as0004')
    assert pair.proprietary and pair.requires == toolchains.get('sn-n64-272-0001').requires
    pins = {(p['url'], p['sha256']) for p in pair.parts}
    assert pins <= {(p['url'], p['sha256']) for t in ('sn-n64-272-0001', 'sn-n64-272-0004') for p in toolchains.get(t).parts}
    # the 0004 assembler is saved under its own name, so 0001's own asn64.exe stays beside it
    assert {p.get('binary') for p in pair.parts} == {None, 'asn64-0004.exe'}
    assert '{tc}/asn64-0004.exe' in pair.cmd and '{tc}/cc1n64.exe' in pair.cmd
    assert pair.flags == toolchains.get('sn-n64-272-0001').flags
    assert pair.own_copy is False


def test_sn_0001_with_0004_assembler_loads_doubles_with_one_ldc1(tmp_path):
    ids = ['sn-n64-272-0001', 'sn-n64-272-0001-as0004', 'sn-n64-272-0004']
    if any(toolchains.installed(t) is None for t in [*ids, 'wibo', 'psyq-obj-parser']):
        pytest.skip('needs the installed SN 2.7.2 packs (proprietary: accepted in Setup)')
    code = {}
    for tid in ids:
        result = compile_source(compiler_config(tmp_path, {'compiler': {'toolchain': tid}}), '',
                                'double g; double probe(double x){return x*g+2.5;}')
        assert result.ok, result.log
        code[tid] = extract_function(result.obj, 'probe').code
    ldc1 = lambda c: [c[i:i + 4] for i in range(0, len(c), 4) if c[i] >> 2 == 0x35]
    assert not ldc1(code[ids[0]]) and len(ldc1(code[ids[1]])) == 2  # 0001 splits l.d into lwc1 pairs
    assert code[ids[1]] == code[ids[2]]  # same code here as 0004, whose compiler differs elsewhere


def test_native_cpp_only_for_a_compared_cppn64_on_a_mac(tmp_path, monkeypatch):
    from decompnet.consoles.n64 import sn64
    compared, other, native = tmp_path / 'cppn64.exe', tmp_path / 'other.exe', tmp_path / 'cpp'
    compared.write_bytes(b'compared build');other.write_bytes(b'another build');native.touch()
    monkeypatch.setattr(sn64, 'NATIVE_CPP', {sn64.hashlib.sha256(b'compared build').hexdigest()})
    monkeypatch.setattr(sn64.sys, 'platform', 'darwin')
    assert sn64.native_cpp(compared, native) == native
    assert sn64.native_cpp(other, native) is None  # (0004, 0006 and 2.8.1 ship their own preprocessors)
    assert sn64.native_cpp(compared, None) is None and sn64.native_cpp(compared, tmp_path / 'missing') is None
    monkeypatch.setattr(sn64.sys, 'platform', 'linux')  # (wibo is native there: starting it costs little)
    assert sn64.native_cpp(compared, native) is None


def test_the_native_cpp_hands_cc1_the_same_crlf_text(tmp_path, monkeypatch):
    from decompnet.consoles.n64 import sn64
    tools = {key: tmp_path / key for key in ['cc', 'cpp', 'assembler', 'converter', 'runner']}
    for tool in tools.values():
        tool.touch()
    native = tmp_path / 'native-cpp';native.touch()
    monkeypatch.setattr(sn64, 'native_cpp', lambda cpp, given: given)
    src, out = tmp_path / 'probe.c', tmp_path / 'probe.o'
    src.write_text('int probe(void){return 0;}')
    seen = []
    def run(argv, **kwargs):
        seen.append(argv)
        output = Path(argv[argv.index('-o') + 1])
        if argv[0] == str(native):
            output.write_bytes(b'int probe(void)\n{return 0;}\n')
        elif Path(argv[1] if argv[0] == str(tools['runner']) else argv[0]).name == 'cc':
            assert Path(argv[-3]).read_bytes() == b'int probe(void)\r\n{return 0;}\r\n'
            output.write_bytes(b'.text\n')
        else:
            output.write_bytes(b'\x7fELF\x01\x02' if argv[0] == str(tools['converter']) else b'.text\n')
        return SimpleNamespace(returncode=0)
    monkeypatch.setattr(subprocess, 'run', run)
    sn_compile(**tools, source=src, output=out, include=tmp_path, flags=['-O2', '-DTEST=1'], native=native)
    assert seen[0][0] == str(native) and '-DTEST=1' in seen[0] and seen[0][-3:] == [str(src), '-o', str(out.with_suffix('.sn.i'))]
    assert seen[1][:2] == [str(tools['runner']), str(tools['cc'])]


@pytest.mark.parametrize('present', [True, False])
def test_an_optional_tool_is_mounted_when_installed_and_its_argument_empty_when_not(tmp_path, monkeypatch, present):
    tc = toolchains.get('sn-n64-272-0001')
    assert tc.optional == ['sn-n64-272-970404'] and 'sn-n64-272-970404' not in tc.requires
    folders = {tid: tmp_path / tid for tid in ['sn-n64-272-0001', *tc.requires, 'sn-n64-272-970404']}
    monkeypatch.setattr(toolchains, 'runtime_dirs', lambda tid: tuple(folders[t] for t in [tid, *toolchains.get(tid).requires]))
    monkeypatch.setattr(toolchains, 'installed', lambda tid, *a, **k: {} if present or tid != 'sn-n64-272-970404' else None)
    monkeypatch.setattr(toolchains, 'path', lambda tid, *a, **k: folders[tid])
    cfg = compiler_config(tmp_path, {'compiler': {'toolchain': 'sn-n64-272-0001'}})
    given = cfg.cmd[cfg.cmd.index('--native-cpp') + 1]
    assert not any('{tc?:' in arg for arg in cfg.cmd)
    if present:
        assert given == str(folders['sn-n64-272-970404'] / 'cpp') and str(folders['sn-n64-272-970404']) in cfg.ro_paths
    else:
        assert given == '' and str(folders['sn-n64-272-970404']) not in cfg.ro_paths


def built(obj):
    """What an object holds, without the source-file symbol the converter names after its temporary file (two runs
    of the same pipeline differ there)."""
    import io

    from elftools.elf.elffile import ELFFile
    from elftools.elf.relocation import RelocationSection
    from elftools.elf.sections import SymbolTableSection
    elf = ELFFile(io.BytesIO(obj))
    value = []
    for section in elf.iter_sections():
        if isinstance(section, SymbolTableSection):
            value.append(sorted((s.name, s['st_value'], s['st_size'], s['st_info']['type'], s['st_shndx'])
                                for s in section.iter_symbols() if s['st_info']['type'] != 'STT_FILE'))
        elif isinstance(section, RelocationSection):
            value.append((section.name, [(r['r_offset'], r['r_info_type']) for r in section.iter_relocations()]))
        elif section['sh_type'] in ('SHT_PROGBITS', 'SHT_NOBITS'):
            value.append((section.name, section['sh_size'], section.data() if section['sh_type'] == 'SHT_PROGBITS' else b''))
    return value


def test_native_cpp_builds_the_same_objects_as_cppn64(tmp_path):
    """Real compilers: the same code, data, relocations and symbols whether build 0001's preprocessor runs under
    wibo or natively."""
    import sys
    tid = 'sn-n64-272-0001'
    if sys.platform != 'darwin' or any(toolchains.installed(t) is None for t in [tid, 'wibo', 'psyq-obj-parser', 'sn-n64-272-970404']):
        pytest.skip('needs a Mac with SN64 0001, wibo, the converter and the reconstructed SN64 GCC installed')
    cfg = compiler_config(tmp_path, {'compiler': {'toolchain': tid}})
    assert cfg.cmd[cfg.cmd.index('--native-cpp') + 1].endswith('/cpp')
    without = compiler_config(tmp_path, {'compiler': {'toolchain': tid}})
    without.cmd = [arg if not arg.endswith('sn-n64-272-970404/cpp') else '' for arg in without.cmd]
    header = '#define SQ(x) ((x)*(x))\ntypedef struct { int a, b; } Pair;\nextern int gValue;\n'
    for source in ['int probe(int a,int b){return a+b;}',
                   'int probe(Pair *p, int n) { int i, t = 0; for (i = 0; i < n; i++) t += SQ(p[i].a) - p[i].b; return t + gValue; }',
                   'float probe(float x){ /* comment */ return x*1.25f; }\n#line 40 "other.c"\nint second(void){return __LINE__;}']:
        native, original = compile_source(cfg, header, source), compile_source(without, header, source)
        assert native.ok and original.ok, (native.log, original.log)
        assert built(native.obj) == built(original.obj)


@pytest.mark.parametrize('tid', ['sn-n64-272-0001', 'sn-n64-272-0001-as0004', 'sn-n64-272-0006'])
def test_original_sn64_uses_its_cpp_frontend_for_methods(tmp_path, tid):
    if any(toolchains.installed(t) is None for t in (tid, 'wibo', 'psyq-obj-parser')):
        pytest.skip('needs the accepted SN64 compiler and pinned tools')
    if not (toolchains.require(tid) / 'cc1pln64.exe').is_file():
        pytest.skip('the C++ frontend is absent; reinstall the pinned compiler pack')
    cfg = compiler_config(tmp_path, {'compiler': {'toolchain': tid}})
    assert cfg.cplusplus
    c = compile_source(cfg, '', 'int probe(int a,int b){return a+b;}')
    assert c.ok and c.language == 'c', c.log
    assert extract_function(c.obj, 'probe').code == bytes.fromhex('03e0000800851021')
    cpp = compile_source(cfg, '', '#ifndef __cplusplus\n#error expected C++\n#endif\n'
                         'class Counter { public: int value; int next(); }; '
                         'int Counter::next(){return ++value;}')
    assert cpp.ok and cpp.language == 'c++', cpp.log
    code = bytes.fromhex('8c8200002442000103e00008ac820000')
    assert extract_function(cpp.obj, 'next__7Counter').code == code
    from decompnet.rom.match import RomTarget, link
    from decompnet.rom.symbols import SymbolTable
    verdict = link(cpp.obj, 'next__7Counter', RomTarget('next__7Counter', 0x80001000, code, []),
                   SymbolTable([]), lambda *_: None)
    assert verdict.exact, verdict.problems


def test_sn64_cpp_preprocessor_defines_the_cpp_language(tmp_path, monkeypatch):
    tools = {name: tmp_path / name for name in ('cc1pln64.exe', 'cpp', 'assembler', 'converter', 'runner')}
    for path in tools.values():
        path.touch()
    source = tmp_path / 'unit.cpp'
    source.write_text('class Counter {};')
    output = tmp_path / 'unit.o'
    calls = []
    def run(argv, **kwargs):
        calls.append(argv)
        path = Path(argv[argv.index('-o') + 1])
        path.write_bytes(b'\x7fELF\x01\x02' if argv[0] == str(tools['converter']) else b'.text\n')
        return SimpleNamespace(returncode=0)
    monkeypatch.setattr(subprocess, 'run', run)
    from decompnet.consoles.n64 import sn64
    native_checks = []
    monkeypatch.setattr(sn64, 'native_cpp', lambda cpp, native: native_checks.append(native))
    sn_compile(tools['cc1pln64.exe'], tools['cpp'], tools['assembler'], tools['converter'], tools['runner'],
               source, output, tmp_path, [], native=tmp_path / 'native-cpp')
    assert native_checks == [None]  # the native preprocessor was validated only on C
    assert '-D__cplusplus=1' in calls[0] and '-D_LANGUAGE_C_PLUS_PLUS' in calls[0]
    assert '-D_LANGUAGE_C' not in calls[0]


def test_sn64_driver_selects_frontend_from_source_extension(tmp_path, monkeypatch):
    import sys

    from decompnet.consoles.n64 import sn64

    selected = []
    monkeypatch.setattr(sn64, 'compile_source', lambda cc, *args: selected.append(cc))
    for suffix in ('c', 'cpp'):
        monkeypatch.setattr(sys, 'argv', ['sn64.py', '--cc', '/tools/cc1n64.exe', '--cxx', '/tools/cc1pln64.exe',
                                       '--cpp', '/tools/cppn64.exe', '--assembler', '/tools/asn64.exe',
                                       '--converter', '/tools/converter', '--runner', '/tools/wibo',
                                       str(tmp_path / f'unit.{suffix}'), str(tmp_path / 'unit.o'), str(tmp_path)])
        sn64.main()
    assert selected == [Path('/tools/cc1n64.exe'), Path('/tools/cc1pln64.exe')]


def test_rust_sn64_driver_selected_by_default_and_respects_opt_out(tmp_path, monkeypatch):
    from decompnet import project
    from decompnet.app import mcp_gateway

    exe = mcp_gateway.built()
    if exe is None or not exe.is_file():
        pytest.skip('needs built decomp-mcp-gateway binary')
    help_res = subprocess.run([str(exe), 'sn64', '--help'], capture_output=True, text=True, check=False)
    if help_res.returncode != 0 or '--cc' not in (help_res.stdout + help_res.stderr):
        pytest.skip('gateway binary does not have sn64 subcommand')
    monkeypatch.setenv('DECOMP_MCP_GATEWAY', str(exe))

    tc = toolchains.get('sn-n64-272-0001')
    folders = {tid: tmp_path / tid for tid in ['sn-n64-272-0001', *tc.requires]}
    monkeypatch.setattr(toolchains, 'runtime_dirs', lambda tid: tuple(folders[t] for t in [tid, *toolchains.get(tid).requires]))
    monkeypatch.setattr(toolchains, 'installed', lambda tid, *a, **k: None)

    monkeypatch.delenv('DECOMP_RUST_SN64', raising=False)
    cfg = compiler_config(tmp_path, {'compiler': {'toolchain': 'sn-n64-272-0001'}})
    assert cfg.cmd[:2] == [str(exe), 'sn64']
    assert str(exe.resolve().parent) in cfg.ro_paths
    from decompnet.app.compiler_diagnostics import driver_cc1_words
    words = driver_cc1_words(cfg)
    assert words is not None and words[-3:] == ['IN.i', '-o', 'OUT.s']

    for opt_out in ('off', '0', 'false', 'no'):
        monkeypatch.setenv('DECOMP_RUST_SN64', opt_out)
        fallback = compiler_config(tmp_path, {'compiler': {'toolchain': 'sn-n64-272-0001'}})
        assert any('sn64.py' in arg for arg in fallback.cmd)
        assert fallback.cmd[:2] != [str(exe), 'sn64']
    assert project._RUST_DRIVER_PROBED.get((str(exe), 'sn64')) is True


def test_rust_sn64_driver_parity_with_python_all_modes(tmp_path):
    import sys

    from decompnet.app import mcp_gateway

    exe = mcp_gateway.built()
    if exe is None or not exe.is_file():
        pytest.skip('needs built decomp-mcp-gateway binary')
    help_res = subprocess.run([str(exe), 'sn64', '--help'], capture_output=True, text=True, check=False)
    if help_res.returncode != 0 or '--cc' not in (help_res.stdout + help_res.stderr):
        pytest.skip('gateway binary does not have sn64 subcommand')

    sn64_py = Path(__file__).resolve().parents[1] / 'src/decompnet/consoles/n64/sn64.py'
    sample_asm = (
        '.version "2.7"\n'
        '.type probe,@function\n'
        '.size probe,8\n'
        '.section .rodata\n'
        '.rodata\n'
        '.section ".rodata", "a"\n'
        '  .section \'.rodata\'\n'
        'jtbl:\n'
        '.word .L1\n'
        '.text\n'
        '.ent probe\n'
        'probe:\n'
        '\tdiv\t$2,$4,$5\n'
        '\tremu\t$3,$4,$5\n'
        ' j $31\n'
        ' nop\n'
        '.end probe\n'
        '# .rodata comment\n'
        '.section .rodata.str1.4\n'
    )

    tools = tmp_path / 'tools'
    tools.mkdir()
    # Stub runner/tools written as executable Python scripts that record argv and write expected outputs.
    stub_script = (
        f'#!{sys.executable}\n'
        'import json, os, sys\n'
        'from pathlib import Path\n'
        'log_path = Path(os.environ["SN64_TEST_LOG"])\n'
        'with log_path.open("a", encoding="utf-8") as f:\n'
        '    f.write(json.dumps(sys.argv) + "\\n")\n'
        'args = sys.argv[1:]\n'
        'out = Path(args[args.index("-o") + 1])\n'
        'mode = os.environ.get("SN64_TEST_ELF", "valid")\n'
        'if out.suffix == ".o":\n'
        '    out.write_bytes(b"\\x7fELF\\x01\\x02\\x01\\x00" if mode == "valid" else b"NOTELF")\n'
        'elif out.name.endswith(".sn.s"):\n'
        f'    out.write_text({sample_asm!r}, encoding="utf-8")\n'
        'else:\n'
        '    out.write_bytes(b"preprocessed\\n")\n'
    )
    for name in ('runner', 'cc1n64.exe', 'cc1pln64.exe', 'cppn64.exe', 'asn64.exe',
                 'converter', 'gcc', 'cc1', 'cpp', 'as', 'modern-asn64.py'):
        p = tools / name
        p.write_text(stub_script, encoding='utf-8')
        p.chmod(0o755)

    inc = tmp_path / 'include'
    inc.mkdir()

    def run_both(label, extra_args, suffix='c', elf_mode='valid', flags=('-O2', '-G8', '-DTEST=1')):
        src = tmp_path / f'{label}.{suffix}'
        src.write_text('int probe(void) { return 0; }\n', encoding='utf-8')
        results = {}
        for kind, prefix in (('py', [sys.executable, str(sn64_py)]), ('rs', [str(exe), 'sn64'])):
            out_dir = tmp_path / f'{label}_{kind}'
            out_dir.mkdir(exist_ok=True)
            out = out_dir / 'out.o'
            log = out_dir / 'calls.jsonl'
            env = {**dict(subprocess.os.environ), 'SN64_TEST_LOG': str(log), 'SN64_TEST_ELF': elf_mode}
            res = subprocess.run([*prefix, *extra_args, str(src), str(out), str(inc), *flags],
                                 capture_output=True, text=True, env=env, check=False)
            asm_file = out.with_suffix('.sn.s')
            results[kind] = (res.returncode, asm_file.read_bytes() if asm_file.is_file() else None,
                             log.read_text(encoding='utf-8') if log.is_file() else '')
        return results

    # 1. Original SN64 C mode + C++ mode
    for label, suffix in (('orig_c', 'c'), ('orig_cpp', 'cpp')):
        res = run_both(label, [
            '--cc', str(tools / 'cc1n64.exe'),
            '--cxx', str(tools / 'cc1pln64.exe'),
            '--cpp', str(tools / 'cppn64.exe'),
            '--native-cpp', '',
            '--assembler', str(tools / 'asn64.exe'),
            '--converter', str(tools / 'converter'),
            '--runner', str(tools / 'runner'),
        ], suffix=suffix)
        assert res['py'][0] == 0 and res['rs'][0] == 0
        assert res['rs'][1] == res['py'][1] == assembler_input(sample_asm).encode('utf-8')
        # Verify C++ selected cc1pln64.exe and -D__cplusplus=1
        if suffix == 'cpp':
            assert 'cc1pln64.exe' in res['rs'][2] and '-D__cplusplus=1' in res['rs'][2]
        else:
            assert 'cc1n64.exe' in res['rs'][2] and '-D_LANGUAGE_C' in res['rs'][2]

    # 1b. The driver's own -mno-check-zero-division: never given to cc1, every division written bare
    res = run_both('orig_untrapped', [
        '--cc', str(tools / 'cc1n64.exe'),
        '--cpp', str(tools / 'cppn64.exe'),
        '--native-cpp', '',
        '--assembler', str(tools / 'asn64.exe'),
        '--converter', str(tools / 'converter'),
        '--runner', str(tools / 'runner'),
    ], flags=('-O2', '-mno-check-zero-division'))
    assert res['py'][0] == 0 and res['rs'][0] == 0
    assert res['rs'][1] == res['py'][1] == assembler_input(untrapped_divisions(sample_asm)).encode('utf-8')
    assert b'div\t$4,$5\r\n\tmflo\t$2' in res['rs'][1] and b'divu\t$4,$5\r\n\tmfhi\t$3' in res['rs'][1]
    assert '-O2' in res['rs'][2] and 'check-zero-division' not in res['rs'][2] + res['py'][2]

    # 2. GCC/SN pairing mode
    res = run_both('gcc_mode', [
        '--gcc', str(tools / 'gcc'),
        '--assembler', str(tools / 'asn64.exe'),
        '--converter', str(tools / 'converter'),
        '--runner', str(tools / 'runner'),
    ])
    assert res['py'][0] == 0 and res['rs'][0] == 0
    assert res['rs'][1] == res['py'][1] == assembler_input(sample_asm).encode('utf-8')

    # 3. Reconstructed --native mode
    res = run_both('native_mode', [
        '--native',
        '--cc', str(tools / 'cc1'),
        '--cpp', str(tools / 'cpp'),
        '--assembler', str(tools / 'as'),
        '--wrapper', str(tools / 'modern-asn64.py'),
    ])
    assert res['py'][0] == 0 and res['rs'][0] == 0
    assert '-G8' in res['rs'][2] and '-EB' in res['rs'][2]

    # 4. Invalid ELF header rejected identically by both
    res = run_both('bad_elf', [
        '--gcc', str(tools / 'gcc'),
        '--assembler', str(tools / 'asn64.exe'),
        '--converter', str(tools / 'converter'),
        '--runner', str(tools / 'runner'),
    ], elf_mode='invalid')
    assert res['py'][0] != 0 and res['rs'][0] != 0


def test_the_no_divide_checks_option_reaches_the_driver_not_cc1(tmp_path, monkeypatch):
    """`-mno-check-zero-division` is the driver's: cc1n64 refuses it, the assembly gets the bare divisions."""
    tools = {key: tmp_path / key for key in ['cc', 'cpp', 'assembler', 'converter', 'runner']}
    for tool in tools.values():
        tool.touch()
    src, out = tmp_path / 'f.c', tmp_path / 'f.o'
    src.write_text('int f(int a, int b){return a/b;}')
    seen, assembled = [], []

    def run(argv, **kwargs):
        seen.append(argv)
        output = Path(argv[argv.index('-o') + 1])
        if argv[0] == str(tools['converter']):
            output.write_bytes(b'\x7fELF\x01\x02')
        elif output.suffix == '.obj':
            assembled.append(Path(argv[-1]).read_bytes().decode())
        else:
            output.write_text('\tdiv\t$2,$4,$5\n\tj\t$31\n')
        return SimpleNamespace(returncode=0)
    monkeypatch.setattr(subprocess, 'run', run)
    sn_compile(**tools, source=src, output=out, include=tmp_path, flags=['-O2', '-mno-check-zero-division'])
    cc1 = next(argv for argv in seen if argv[1] == str(tools['cc']))
    assert '-O2' in cc1 and '-mno-check-zero-division' not in cc1
    assert assembled == ['\tdiv\t$4,$5\r\n\tmflo\t$2\r\n\tj\t$31\r\n']
    seen.clear(), assembled.clear()
    sn_compile(**tools, source=src, output=out, include=tmp_path, flags=['-O2'])
    assert assembled == ['\tdiv\t$2,$4,$5\r\n\tj\t$31\r\n']  # without it, asn64 gets cc1's macro and adds the checks


def test_the_pass_dump_command_leaves_out_the_drivers_own_option(tmp_path):
    from decompnet.app.compiler_diagnostics import driver_cc1_words
    cfg = compiler_config(tmp_path, {'compiler': {'toolchain': 'sn-n64-281',
                                                  'flags': ['-O2', '-mfp32', '-mno-check-zero-division']}})
    words = driver_cc1_words(cfg)
    if words is None:
        pytest.skip('this configuration runs no cc1 through the driver')
    assert '-mfp32' in words and '-mno-check-zero-division' not in words


@pytest.mark.parametrize('tid', ['sn-n64-281', 'sn-n64-272-0001', 'sn-n64-272-0001-as0004', 'sn-n64-272-0004', 'sn-n64-272-0006'])
def test_original_sn64_divides_without_checks_under_the_drivers_option(tmp_path, tid):
    """asn64 checks every division cc1n64 writes; with the option the object has the bare `div $0` and `mflo` an N64
    game's own code has (and still has the checks without it)."""
    if any(toolchains.installed(t) is None for t in [tid, 'wibo', 'psyq-obj-parser']):
        pytest.skip('needs accepted local SN64 compilers, wibo and the pinned converter')
    if not all((toolchains.require(tid) / name).is_file() for name in ['cc1n64.exe', 'cppn64.exe', 'asn64.exe']):
        pytest.skip('older compiler-only pack needs reinstalling with its preprocessor and assembler')
    source = 'int probe(int a, int b){return a / b;}\nunsigned rest(unsigned a, unsigned b){return a % b;}'
    words = {}
    for name, extra in (('plain', []), ('bare', ['-mno-check-zero-division'])):
        cfg = compiler_config(tmp_path, {'compiler': {'toolchain': tid,
                                                      'flags': [*toolchains.get(tid).flags, *extra]}})
        result = compile_source(cfg, '', source)
        assert result.ok, result.log
        words[name] = {fn: [int.from_bytes(code[i:i + 4], 'big') for i in range(0, len(code), 4)]
                       for fn in ('probe', 'rest') for code in [extract_function(result.obj, fn).code]}
    is_break = lambda w: w >> 26 == 0 and w & 63 == 0x0D  # noqa: E731
    assert any(is_break(w) for w in words['plain']['probe']) and any(is_break(w) for w in words['plain']['rest'])
    assert not any(is_break(w) for fn in ('probe', 'rest') for w in words['bare'][fn])
    assert words['bare']['probe'][:2] == [0x0085001A, 0x00001012]  # div $zero, $a0, $a1; mflo $v0
    assert words['bare']['rest'][:2] == [0x0085001B, 0x00001010]   # divu $zero, $a0, $a1; mfhi $v0


def test_rounded_casts_turns_the_next_truncation_into_a_round():
    mark = '#APP\n#SNROUND\n#NO_APP\n'
    text = f'\tlwc1\t$f0,0($4)\n{mark}\ttrunc.w.s\t$f2,$f0\n\ttrunc.w.s\t$f4,$f0\n{mark}\ttrunc.w.d\t$f6,$f0\n'
    assert rounded_casts(text) == ('\tlwc1\t$f0,0($4)\n\tround.w.s\t$f2,$f0\n\ttrunc.w.s\t$f4,$f0\n'
                                   '\tround.w.d\t$f6,$f0\n')
    assert rounded_casts('\ttrunc.w.s\t$f2,$f0\n') == '\ttrunc.w.s\t$f2,$f0\n'


def test_sn281_round_intrinsic_emits_round_w_s_and_keeps_the_cast_schedule(tmp_path):
    if any(toolchains.installed(t) is None for t in ['sn-n64-281', 'wibo', 'psyq-obj-parser']):
        pytest.skip('needs accepted local SN64 compilers, wibo and the pinned converter')
    cfg = compiler_config(tmp_path, {'compiler': {'toolchain': 'sn-n64-281', 'flags': ['-O2', '-G0', '-mips3']}})
    body = 'void f(float *v, int *o, int n){ int i; for(i=0;i<n;i++){ o[i]=%s(v[i]*2.0f); } }'
    plain = compile_source(cfg, '', body % '(int)')
    rounded = compile_source(cfg, '', body % '__builtin_sn_round_w_s')
    assert plain.ok and rounded.ok, rounded.log
    a, b = (extract_function(r.obj, 'f').code for r in (plain, rounded))
    diff = [i for i in range(0, len(a), 4) if a[i:i + 4] != b[i:i + 4]]
    assert len(a) == len(b) and len(diff) == 1
    # trunc.w.s is function 0x0D, round.w.s function 0x0C of the COP1 word
    assert a[diff[0] + 3] & 0x3F == 0x0D and b[diff[0] + 3] & 0x3F == 0x0C, (a.hex(), b.hex())


def test_round_store_define_is_the_same_in_the_gateway():
    rust = (Path(__file__).resolve().parents[1] / 'gateway' / 'src' / 'sn64.rs').read_text()
    line = re.search(r'pub const ROUND_STORE_DEFINE: &str =\s*"((?:[^"\\]|\\.)*)";', rust)
    assert line, 'gateway/src/sn64.rs has no ROUND_STORE_DEFINE'
    assert line.group(1).replace('\\"', '"').replace('\\\\', '\\') == sn64.ROUND_STORE_DEFINE


def test_sn281_round_store_intrinsic_rounds_in_place_into_the_stored_register(tmp_path):
    if any(toolchains.installed(t) is None for t in ['sn-n64-281', 'wibo', 'psyq-obj-parser']):
        pytest.skip('needs accepted local SN64 compilers, wibo and the pinned converter')
    cfg = compiler_config(tmp_path, {'compiler': {'toolchain': 'sn-n64-281', 'flags': ['-O2', '-G0', '-mips3']}})
    body = 'void f(float *v, short *o){ __builtin_sn_round_w_s_to(o[0], v[0]); }'
    result = compile_source(cfg, '', body)
    assert result.ok, result.log
    words = [int.from_bytes(w, 'big') for w in (lambda c: [c[i:i + 4] for i in range(0, len(c), 4)])(
        extract_function(result.obj, 'f').code)]
    cop1 = [w for w in words if w >> 26 == 0x11]
    rounds = [w for w in cop1 if (w >> 21) & 0x1F == 0x10 and w & 0x3F == 0x0C]   # round.w.s
    moves = [w for w in cop1 if (w >> 21) & 0x1F == 0x00]                          # mfc1
    assert len(rounds) == 1 and len(moves) == 1, [hex(w) for w in words]
    fs, fd = (rounds[0] >> 11) & 0x1F, (rounds[0] >> 6) & 0x1F
    assert fs == fd == (moves[0] >> 11) & 0x1F   # rounded in place, moved out from the same register
    rt = (moves[0] >> 16) & 0x1F
    assert any(w >> 26 == 0x29 and (w >> 16) & 0x1F == rt for w in words)   # sh of the moved register


@pytest.mark.skipif(sys.platform == 'win32', reason='the stub tools are shell scripts')
def test_a_hanging_native_cc1_gives_up_in_time_for_the_original(tmp_path, monkeypatch):
    """cc1-native hangs on input cc1n64.exe compiles in under a second: it must not use up the caller's limit."""
    cc, native, runner = (tmp_path / name for name in ('cc1n64.exe', 'cc1-native', 'wibo'))
    cc.write_bytes(b'preserved compiler')
    native.write_text('#!/bin/sh\nexec sleep 60\n')
    runner.write_text('#!/bin/sh\nfor last; do :; done\necho assembly > "$last"\n')
    for tool in (native, runner):
        tool.chmod(0o755)
    monkeypatch.setattr(sn64, 'native_cc1', lambda *_: native)
    monkeypatch.setenv(sn64.CALLER_TIMEOUT, '5')
    assembly = tmp_path / 'candidate.sn.s'
    started = time.monotonic()

    sn64.compile_assembly(cc, runner, tmp_path / 'candidate.c', assembly, ['-o', assembly], sn64.step_runner())

    assert 2.5 < time.monotonic() - started < 5
    assert assembly.read_text() == 'assembly\n'


@pytest.mark.parametrize(('budget', 'program', 'expected'), [
    ('20', 'cc1-native', 12), ('300', 'cc1-native', 30), (None, 'cc1-native', 30), ('20', 'wibo', 30),
])
def test_a_native_tool_gets_a_share_of_the_callers_time(monkeypatch, budget, program, expected):
    """A slow large function keeps most of the limit; an exported build, with no caller, keeps the step limit."""
    seen = []
    monkeypatch.setattr(sn64.subprocess, 'run', lambda argv, **options: seen.append(options['timeout']))
    if budget is None:
        monkeypatch.delenv(sn64.CALLER_TIMEOUT, raising=False)
    else:
        monkeypatch.setenv(sn64.CALLER_TIMEOUT, budget)
    sn64.step_runner()([program])
    assert seen == [pytest.approx(expected, abs=0.5)]


def test_the_compiler_tells_its_driver_the_time_limit(tmp_path):
    from decompnet import compiler

    cfg = compiler.CompilerConfig(cmd=[], sandbox='none')
    code = 'import os; print(os.environ[%r])' % sn64.CALLER_TIMEOUT
    result = compiler.run_in(cfg, tmp_path, [sys.executable, '-c', code], timeout=17)
    assert compiler.CALLER_TIMEOUT == sn64.CALLER_TIMEOUT
    assert float(result.stdout) == 17
