"""Export builds index function source files once, including shared-source aliases."""
import hashlib
import importlib.util
import json
import sys
from pathlib import Path
from types import SimpleNamespace

from decompnet.rom import export as rom_export


def builder(tmp_path, functions, monkeypatch):
    script = tmp_path/'build.py'
    script.write_text(Path(rom_export.__file__).with_name('export_build.py').read_text())
    (tmp_path/'export_entry.py').write_text(Path(rom_export.__file__).with_name('export_entry.py').read_text())
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.delitem(sys.modules, 'export_entry', raising=False)
    (tmp_path/'build.json').write_text(json.dumps({'functions':functions,'compiler':{'toolchain':'test','flags':[]}}))
    spec = importlib.util.spec_from_file_location('test_export_builder', script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, 'binutils', lambda _: 'unused-assembler')
    monkeypatch.setattr(module, 'compiler_config', lambda *_: SimpleNamespace(cmd=['compiler','{src}','{obj}']))
    def compile_object(cfg, root, argv, *, inputs, outputs):
        (root/outputs[0]).write_bytes(b'object')
        return SimpleNamespace(returncode=0, stdout='', stderr='')
    monkeypatch.setattr(module, 'run_in', compile_object)
    monkeypatch.setattr(module, 'trim', lambda _:None)
    monkeypatch.setattr(module, 'weaken_data', lambda _:None)
    return module


def test_linker_symbols_format_negative_bss_size_as_signed_hex(tmp_path, monkeypatch):
    module = builder(tmp_path, [], monkeypatch)
    (tmp_path/'baserom.z64').write_bytes(bytes(64))
    module.B.update(image='baserom.z64', symbols={}, segments=[dict(name='main', kind='code',
        start=0, end=64, vram=0x80000400, bss_vram=0x80062e40, bss_size=0, pieces=[], bss=[])])
    monkeypatch.setattr(module, 'segment_addresses', lambda: {'main_BSS_END': 0x76a00})
    script = module.linker_script({}, [], [])
    assert 'main_BSS_START = 0x80062E40;' in script
    assert 'main_BSS_END = 0x76A00;' in script
    assert 'main_BSS_SIZE = -0x7FFEC440;' in script


def test_building_many_functions_reads_each_source_path_once(tmp_path, monkeypatch):
    functions = [{'name':f'f{i}','vram':i*16,'c':f'src/f{i}.c'} for i in range(64)]
    module = builder(tmp_path, functions, monkeypatch)
    reads = []
    monkeypatch.setattr(module, 'c_source', lambda fn: reads.append(fn['name']) or fn['c'])
    module.build_objects([('c',fn['c'],f"build/{fn['name']}.o") for fn in functions])
    assert reads == [fn['name'] for fn in functions]
    assert len(list((tmp_path/'build').glob('*.o'))) == len(functions)


def test_source_aliases_keep_existing_compiler_and_entry_selection(tmp_path, monkeypatch):
    functions = [{'name':'first','vram':0,'c':'src/shared.c','entry_only':True},
                 {'name':'last','vram':16,'c':'src/shared.c'}]
    module = builder(tmp_path, functions, monkeypatch)
    monkeypatch.setattr(module, 'c_source', lambda fn:fn['c'])
    compilers, entries = [], []
    def compiler_for(cfg, address, fn):
        compilers.append(fn['name'])
        return cfg['compiler']
    monkeypatch.setattr(module, 'compiler_for', compiler_for)
    monkeypatch.setattr(module, 'normalize_entry', lambda fn,_:entries.append(fn['name']))
    module.build_objects([('c','src/shared.c','build/shared.o')])
    assert compilers == ['last'] and entries == ['first']


def test_check_accepts_the_c_symbol_and_old_splitter_name(tmp_path, monkeypatch):
    from decompnet import compiler
    from decompnet.rom import export_entry, match, split

    from .test_export_entry import object_file

    fn = {'name':'old_entry','symbol':'renamed_entry','vram':0x80001000,
          'c':'src/entry.c','asm':'target.s','seg':'game','rom':0}
    module = builder(tmp_path, [fn], monkeypatch)
    module.B.update(platform='n64', symbols={}, labels={}, big_endian=True, segments=[{'kind':'code','start':0,'end':8,'vram':0x80001000}], image='baserom',
                    sha1=hashlib.sha1(b'original').hexdigest())
    (tmp_path/'baserom').write_bytes(b'original')
    (tmp_path/'src').mkdir()
    (tmp_path/fn['c']).write_text('int renamed_entry(void) { return 3; }')
    monkeypatch.setattr(module, 'setup', lambda:None)
    obj = export_entry.object_for(object_file(), 'renamed_entry', bytes.fromhex('03e0000824020003'))
    monkeypatch.setattr(compiler, 'compile_source', lambda *args, **kwargs:SimpleNamespace(ok=True, obj=obj))
    monkeypatch.setattr(split, 'parse_function', lambda *args:None)
    monkeypatch.setattr(match, 'target_from_split', lambda *args:SimpleNamespace(code=b'original',vram=0x80001000,relocs=[]))
    inferred = {}
    def link(obj, symbol, target, table, read):
        assert symbol == 'renamed_entry'
        assert table.resolve('old_entry') == table.resolve('renamed_entry') == fn['vram']
        return SimpleNamespace(exact=True, placements={}, missing_data_reads=[], inferred_library_calls=inferred,
                               linked_code=bytes.fromhex('03e0000824020003'))
    monkeypatch.setattr(match, 'link', link)
    assert module.check('old_entry')
    assert module.check('renamed_entry')
    assert not module.B['functions'][0].get('entry_only')
    # As the export does: a library call only this target names (sqrtf) has no address in the full link.
    inferred['sqrtf'] = 0x80002000
    assert module.check('old_entry')
    assert module.B['functions'][0]['entry_only'] and module.B['functions'][0]['own'] == {}
    assert module.B['functions'][0]['links']['calls'] == {'sqrtf': 0x80002000}
    inferred.clear()
    assert module.check('old_entry')
    assert not {'entry_only', 'links'} & module.B['functions'][0].keys()
    module.B['functions'][0]['shared_delay'] = {'size': 12, 'relocs': []}
    monkeypatch.setattr(sys.modules['export_entry'], 'shared_delay_target', lambda _image, _b, _fn, target: target)
    assert module.check('old_entry')
    assert module.B['functions'][0]['entry_only']


def test_check_rejects_unverified_data_and_preserves_manifest(tmp_path, monkeypatch, capsys):
    from decompnet import compiler
    from decompnet.rom import match, split

    from .test_export_entry import object_file

    fn = {'name':'entry','vram':0x80001000,'rom':0,'c':'src/entry.c','asm':'target.s','seg':'game'}
    module = builder(tmp_path, [fn], monkeypatch)
    image = b'original' + bytes.fromhex('12345678')
    module.B.update(symbols={}, labels={}, big_endian=True, segments=[{'kind':'code','start':0,'end':8,'vram':0x80001000}], image='baserom',
                    sha1=hashlib.sha1(image).hexdigest())
    (tmp_path/'baserom').write_bytes(image)
    (tmp_path/'src').mkdir()
    (tmp_path/fn['c']).write_text('int entry(void) { return 3; }')
    original_manifest = (tmp_path/'build.json').read_bytes()
    monkeypatch.setattr(module, 'setup', lambda:None)
    monkeypatch.setattr(compiler, 'compile_source', lambda *args, **kwargs:SimpleNamespace(ok=True, obj=object_file()))
    monkeypatch.setattr(split, 'parse_function', lambda *args:None)
    monkeypatch.setattr(match, 'target_from_split', lambda *args:SimpleNamespace(code=b'original',vram=0x80001000))
    def link(obj, symbol, target, table, read):
        data = read(0x80002000, 4)
        return SimpleNamespace(exact=True, problems=[], placements={}, inferred_library_calls={},
                               missing_data_reads=[] if data == bytes.fromhex('12345678') else [(0x80002000, 4)])
    monkeypatch.setattr(match, 'link', link)
    assert not module.check('entry')
    assert 'unverified constant' in capsys.readouterr().out
    assert (tmp_path/'build.json').read_bytes() == original_manifest
    monkeypatch.setattr(match, 'target_from_split', lambda *args:SimpleNamespace(code=b'changed!',vram=0x80001000))
    assert not module.check('entry')
    assert 'target assembly does not match' in capsys.readouterr().out.lower()
    assert (tmp_path/'build.json').read_bytes() == original_manifest
    monkeypatch.setattr(match, 'target_from_split', lambda *args:SimpleNamespace(code=b'original',vram=0x80001000))
    module.B['data_mappings'] = [{'rom_start':8,'rom_end':12,'vram':0x80002000}]
    assert module.check('entry')
    module.B['data_mappings'].append({'rom_start':0,'rom_end':4,'vram':0x80002000})
    assert not module.check('entry')
    assert 'disagree' in capsys.readouterr().out
    (tmp_path/'baserom').write_bytes(b'changed')
    assert not module.check('entry')
    assert 'verified game image' in capsys.readouterr().out


def test_rebuild_verifies_image_with_mixed_mips_abis(tmp_path, monkeypatch):
    import subprocess

    import pytest

    from decompnet import toolchains

    if toolchains.installed('binutils-mips') is None:
        pytest.skip('needs binutils-mips')
    module = builder(tmp_path, [], monkeypatch)
    prefix = toolchains.binary('binutils-mips').parent / 'mips-ps2-decompals-'
    monkeypatch.setattr(module, 'binutils', lambda tool: str(prefix) + tool)
    (tmp_path / 'build').mkdir()
    todo = []
    expected = bytes.fromhex('03e0000800000000')
    for abi, word in [('32', '0x03e00008'), ('eabi', '0')]:
        src, obj = f'{abi}.s', f'build/{abi}.o'
        (tmp_path / src).write_text(f'.text\n.word {word}\n')
        subprocess.run([module.binutils('as'), '-EB', '-march=vr4300', f'-mabi={abi}',
                        '-no-pad-sections', '-o', obj, src], cwd=tmp_path, check=True)
        todo.append(('asm', src, obj))
    (tmp_path / 'baserom').write_bytes(expected)
    module.B.update(image='baserom', output='build/game.bin', ld_flags=['-EB'])
    monkeypatch.setattr(module, 'setup', lambda: None)
    monkeypatch.setattr(module, 'objects', lambda: (todo, {}, []))
    monkeypatch.setattr(module, 'build_objects', lambda _: None)
    monkeypatch.setattr(module, 'fill_gaps', lambda _: [])
    monkeypatch.setattr(module, 'linker_script', lambda *_: f'SECTIONS {{ .text 0x80000000 : {{ *(.text) }} /DISCARD/ : {{ {module.DISCARD} }} }}')
    assert module.build()
    assert (tmp_path / 'build/game.bin').read_bytes() == expected

    (tmp_path / 'baserom').write_bytes(bytes(len(expected)))
    assert not module.build()


def test_mips_abi_retry_requires_only_abi_diagnostics(tmp_path, monkeypatch):
    module = builder(tmp_path, [], monkeypatch)
    diagnostics = ('ld: entry.o: linking 32-bit code with 64-bit code\n'
                   'ld: entry.o: failed to merge target specific data of file entry.o\n')
    assert module.mixed_mips_abi(diagnostics)
    assert module.mixed_mips_abi(diagnostics + "ld: warning: dot moved backwards before `.own_0'\n")
    assert not module.mixed_mips_abi(diagnostics + 'ld: undefined reference to missing\n')
    assert not module.mixed_mips_abi('ld: cannot find entry.o\n')


def test_placement_index_uses_rom_offsets_for_overlays(tmp_path, monkeypatch):
    module = builder(tmp_path, [], monkeypatch)
    placements = module.placements_by_rom([
        (0x80000000, 0x200, 'overlay2.o'),
        (0x80000000, 0x100, 'overlay1.o'),
        (0x80000004, 0x104, 'tail.o'),
        (0x80000008, None, 'unmapped.o'),
    ])
    assert placements(0x100, 0x200) == [(0x80000000, 0x100, 'overlay1.o'), (0x80000004, 0x104, 'tail.o')]
    assert placements(0x200, 0x204) == [(0x80000000, 0x200, 'overlay2.o')]
    assert placements(0x105, 0x200) == []


def test_pinned_default_compiler_rebuilds_distinct_objects_concurrently(tmp_path, monkeypatch):
    from threading import Event

    from decompnet.rom import export_workers

    functions = [{'name': name, 'vram': i * 8, 'c': f'{name}.c'} for i, name in enumerate(('one', 'two'))]
    module = builder(tmp_path, functions, monkeypatch)
    module.B['compiler'] = {'toolchain': 'gcc-2.7.2-kmc', 'flags': ['-O2'], 'timeout': 20}
    for fn in functions:
        (tmp_path / fn['c']).touch()
    monkeypatch.setattr(export_workers.os, 'cpu_count', lambda: 4)
    monkeypatch.setattr(export_workers.compiler, 'concurrency_limit', lambda: 2)
    compile_object = module.run_in
    second_started = Event()

    def wait_for_second(cfg, root, argv, *, inputs, outputs):
        if outputs == ['one.o']:
            assert second_started.wait(3)
        else:
            second_started.set()
        return compile_object(cfg, root, argv, inputs=inputs, outputs=outputs)

    monkeypatch.setattr(module, 'run_in', wait_for_second)
    module.build_objects([('c', fn['c'], f"{fn['name']}.o") for fn in functions])
    assert (tmp_path / 'one.o').read_bytes() == (tmp_path / 'two.o').read_bytes() == b'object'


def test_only_compilers_and_flags_that_write_no_shared_file_run_at_once():
    import ast
    import re
    from pathlib import Path

    from decompnet.rom import export
    tree = ast.parse(Path(export.__file__).with_name('export_build.py').read_text(encoding='utf-8'))
    rules = {node.targets[0].id: re.compile(ast.literal_eval(node.value.args[0])) for node in tree.body
             if isinstance(node, ast.Assign) and getattr(node.targets[0], 'id', '').startswith('INDEPENDENT_')}
    compilers, flags = rules['INDEPENDENT_COMPILERS'], rules['INDEPENDENT_FLAGS']
    for name in ('gcc-2.7.2-kmc', 'gcc-2.8.1-pm', 'gcc-2.8.1-pm-sn-as', 'sn-n64-281', 'sn-n64-272-0001-as0004'):
        assert compilers.fullmatch(name), name
    for name in ('ido-7.1', 'ido-5.3', 'gcc-2.7.2', 'custom', ''):
        assert not compilers.fullmatch(name), name
    for flag in ('-G0', '-O2', '-O', '-g', '-g3', '-mips3', '-mcpu=VR4300', '-mno-split-addresses',
                 '-fno-schedule-insns2', '-ffast-math', '-DNON_MATCHING', '-Wall', '-w'):
        assert flags.fullmatch(flag), flag
    for flag in ('-save-temps', '-da', '-dr', '-MD', '-MMD', '-MF', '-o', '-pipe', '-Wa,-al=list.txt', '-Wp,-MD,x.d',
                 '-fprofile-arcs', '-ftest-coverage', '-fbranch-probabilities', '-fdump-rtl', '-E', '-S', 'list.txt'):
        assert not flags.fullmatch(flag), flag


def test_a_crashed_link_runs_again_without_debug_information(tmp_path, monkeypatch, capsys):
    import pytest
    module = builder(tmp_path, [], monkeypatch)
    module.B['ld_flags'] = ['-EB']
    monkeypatch.setattr(module, 'binutils', lambda name: name)
    ran = []

    def run(argv, **kwargs):
        ran.append(argv)
        if argv[0] == 'ld':
            links = sum(call[0] == 'ld' for call in ran)
            module.fail('ld --no-keep-memory -EB ... exited with ' + ('-11\nld: ' if links == 1 else '1\nld: build/src/f.o: undefined'))

    monkeypatch.setattr(module, 'run', run)
    with pytest.raises(SystemExit, match='build/src/f.o: undefined'):
        module.link(['build/src/f.o', 'build/src/g.o'])
    assert [call[0] for call in ran] == ['ld', 'objcopy', 'objcopy', 'ld']
    assert ran[1] == ['objcopy', '--strip-debug', 'build/src/f.o']
    assert 'linking again' in capsys.readouterr().out


def test_an_ordinary_link_error_is_reported_at_once(tmp_path, monkeypatch):
    import pytest
    module = builder(tmp_path, [], monkeypatch)
    module.B['ld_flags'] = []
    monkeypatch.setattr(module, 'binutils', lambda name: name)
    ran = []

    def run(argv, **kwargs):
        ran.append(argv)
        module.fail('ld --no-keep-memory ... exited with 1\nld: offset exited with -11 bytes')

    monkeypatch.setattr(module, 'run', run)
    with pytest.raises(SystemExit):
        module.link(['build/src/f.o'])
    assert len(ran) == 1


def test_assembly_extracted_before_a_boundary_change_is_extracted_again(tmp_path, monkeypatch):
    """A function split after asm/ was extracted (an N64 game's function cut in two, the new build.json synced in):
    the build failed on the new function's missing assembly, because only asm/nonmatchings/ itself was checked."""
    functions = [{'name': 'func_80001000', 'seg': 'main', 'vram': 0x80001000, 'rom': 0x1000,
                  'asm': 'asm/nonmatchings/main/func_80001000.s'},
                 {'name': 'func_80001040', 'seg': 'main', 'vram': 0x80001040, 'rom': 0x1040,
                  'asm': 'asm/nonmatchings/main/func_80001040.s'}]
    module = builder(tmp_path, functions, monkeypatch)
    (tmp_path/'splat.yaml').write_text('old\n')
    old = tmp_path/'asm'/'nonmatchings'/'main'
    old.mkdir(parents=True)
    (old/'func_80001000.s').write_text('glabel func_80001000\n')  # (the function before its split)
    assert module.stale_extraction()  # extracted before the record existed, with a function's file missing
    (old/'func_80001040.s').write_text('glabel func_80001040\n')
    assert not module.stale_extraction()  # such a checkout isn't extracted again on every build
    (tmp_path/module.EXTRACTED).write_text(module.extraction_inputs() + '\n')
    assert not module.stale_extraction()
    (tmp_path/'splat.yaml').write_text('new boundaries\n')
    assert module.stale_extraction()  # the recorded extraction no longer matches splat's inputs
