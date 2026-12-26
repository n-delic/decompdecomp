"""ARMv7 PIC/GOT relocation verdicts against the pinned linker's output, using homemade C (#133)."""

from __future__ import annotations

import re
import shutil
import subprocess
from types import SimpleNamespace

import pytest

from decompnet import toolchains
from decompnet.arch import arm
from decompnet.arch.arm_image import Image, image, plt_entries
from decompnet.arch.arm_relocs import thumb_branch
from decompnet.compiler import compile_source
from decompnet.consoles.android import ANDROID, elf
from decompnet.limits import capped
from decompnet.project import compiler_config
from decompnet.rom.symbols import Symbol, SymbolTable


def test_pic_arm_veneer_resolves_its_relative_destination():
    address, target = 0x1000, 0x1400
    offset = (target - address - 12).to_bytes(4, 'little')
    code = bytes.fromhex('04 c0 9f e5 0c c0 8f e0 1c ff 2f e1') + offset
    context = Image(program=code, segments=[(address, 0, len(code))], veneers={address})
    assert context.through_veneer(address) == target


def test_lld_thumb_pic_long_thunk_resolves_its_relative_destination():
    code = bytes.fromhex('41 f2 34 2c c0 f2 01 0c fc 44 60 47')
    context = Image(program=code, segments=[(0x1000, 0, len(code))],
                    veneers={0x1000}, thumb={0x1000})
    assert context.through_veneer(0x1001) == 0x12240

SOURCE = '''int first = 7;
int second = 9;
int get_global(void) { return first; }
void set_global(int x) { first = x; }
const char *get_string(void) { return "native demo"; }
int call_external(int x) { extern int external(int); return external(x); }
int call_local(int x) { return get_global() + x; }
__attribute__((noinline,visibility("hidden"))) int thumb_helper(int x) { return x + 1; }
__attribute__((target("arm"))) int call_thumb(int x) { return thumb_helper(x) + 3; }
__attribute__((target("arm"),noinline,visibility("hidden"))) int arm_helper(int x) { return x + 2; }
int call_arm(int x) { return arm_helper(x) + 4; }
extern int external(int);
extern int external_data;
int local_fn(int x) { return x + 5; }
__attribute__((visibility("hidden"))) int hidden_fn(int x) { return x * 3; }
int (*only[])(int) = { external };
int *only_data[] = { &external_data };
int (*mixed[])(int) = { external, local_fn };
int (*hidden_tab[])(int) = { hidden_fn, external };
const char *strs[] = { "hi", "yo" };
int use_only(int i) { return only[i](i); }
int use_only_data(int i) { return *only_data[i]; }
int use_mixed(int i) { return mixed[i](i); }
int use_hidden(int i) { return hidden_tab[i](i); }
const char *get_str(int i) { return strs[i]; }
'''

# The pack's own flags, for the host LLVM variant below.
FLAGS = ['-O2', '-fPIC', '-march=armv7-a', '-mfloat-abi=softfp', '-mfpu=vfpv3-d16', '-mthumb']


class _Host:
    """Another ARM compiler standing in for the NDK's (#248), a host clang or the pinned Arm GCC: the library and every candidate are built
    by the same compiler, so the judge's linker-facing rules run on machines without the pinned NDK."""

    def __init__(self, command, root):
        self.command, self.root, self.n = command, root, 0

    def __call__(self, header, source):
        self.n += 1
        c = self.root / f'candidate{self.n}.c'
        c.write_text(f'{header}\n{source}')
        run = subprocess.run(capped([*self.command, *FLAGS, '-c', str(c), '-o', str(c.with_suffix('.o'))]), capture_output=True, text=True, timeout=60)
        return SimpleNamespace(ok=run.returncode == 0, log=run.stderr,
                               obj=c.with_suffix('.o').read_bytes() if run.returncode == 0 else None)


# gold is what NDK r10e's arm-linux-androideabi-ld is; its ld.bfd writes the Thumb-to-ARM PLT entries
# (`bx pc; mov r8, r8`); LLD writes its own thunks. "host-lld" is a host clang with LLD and "arm-gnu" the Arm GNU toolchain
# (GCC, whose statics are read from their section's start, and a newer ld.bfd): neither needs the NDK.
@pytest.fixture(scope='module', params=['gold', 'bfd', 'lld', 'host-lld', 'arm-gnu'])
def linked(tmp_path_factory, request):
    return build(tmp_path_factory.mktemp(f'android-relocs-{request.param}'), request.param, SOURCE)


def build(root, tools, source, *link_flags):
    """`source` built and linked as a library with one set of `tools`, and what judging candidates against it needs."""
    if tools == 'host-lld':
        clang = shutil.which('clang')
        if clang is None:
            pytest.skip('needs a host clang with the ARM backend')
        compile = _Host([clang, '-target', 'armv7-none-linux-androideabi'], root)
        probe = compile('', 'int probe(void) { return 0; }')
        if not probe.ok:
            pytest.skip(f'the host clang has no ARM backend: {probe.log[:200]}')
    elif tools == 'arm-gnu':
        if toolchains.installed('arm-gnu') is None:
            pytest.skip('needs the pinned Arm GNU toolchain')
        gnu = toolchains.path('arm-gnu') / 'bin'
        compile = _Host([str(gnu / 'arm-none-eabi-gcc')], root)
    else:
        if toolchains.installed('android-clang-3.5') is None:
            pytest.skip('needs pinned Android Clang 3.5')
        cfg = compiler_config(root, {'compiler': {'toolchain': 'android-clang-3.5'}})
        def compile(header, source):
            return compile_source(cfg, header, source)
    compiled = compile('', source)
    assert compiled.ok, compiled.log
    (root / 'native.o').write_bytes(compiled.obj)
    if tools in ('lld', 'host-lld'):
        linker = shutil.which('ld.lld')
        if linker is None:
            pytest.skip('needs LLVM lld for the Android LLD linker integration')
        command = [linker, '-flavor', 'gnu', '-m', 'armelf_linux_eabi']
    elif tools == 'arm-gnu':
        command = [str(gnu / 'arm-none-eabi-ld.bfd')]
    else:
        gcc = toolchains.path('android-clang-3.5') / 'gcc/bin'
        command = [str(gcc / ('arm-linux-androideabi-ld.bfd' if tools == 'bfd' else
                              'arm-linux-androideabi-ld'))]
    subprocess.run(capped([*command, '-shared', *link_flags, str(root / 'native.o'), '-o', str(root / 'game.so')]),
                   check=True, capture_output=True, timeout=60)
    program = (root / 'game.so').read_bytes()
    split = elf.split(program, root, log=lambda *_: None)
    symbols = SymbolTable([Symbol(f.name, f.vram, f.size, 'func') for f in split.functions]
                          + [Symbol(d.name, d.vram, d.size, d.kind) for d in split.data])
    def read(address, size):
        for segment in split.segments:
            if segment.contains(address, size):
                offset = segment.rom_start + address - segment.vram
                return program[offset:offset + size]
        return None
    return root, compile, compiled.obj, program, split, symbols, read


@pytest.mark.parametrize('name', ['get_global', 'set_global', 'get_string', 'call_external', 'call_local', 'call_thumb', 'call_arm'])
def test_pic_functions_match_the_real_linkers_bytes(linked, name):
    root, compile, obj, program, split, symbols, read = linked
    fn = next(f for f in split.functions if f.name == name)
    target = ANDROID.link_target(ANDROID.target_from_split(fn, symbols.resolve, False, 0), program)
    result = arm.link(obj, name, target, symbols, read)
    assert result.exact, result.problems


def test_got_slots_for_other_symbols_do_not_match(linked):
    root, compile, obj, program, split, symbols, read = linked
    compiled = compile('extern int second;', 'int get_global(void) { return second; }')
    assert compiled.ok, compiled.log
    fn = next(f for f in split.functions if f.name == 'get_global')
    target = ANDROID.link_target(ANDROID.target_from_split(fn, symbols.resolve, False, 0), program)
    result = arm.link(compiled.obj, 'get_global', target, symbols, read)
    assert not result.exact and any('GOT reference' in p for p in result.problems)


def test_own_string_data_is_compared_after_a_relative_relocation(linked):
    root, compile, obj, program, split, symbols, read = linked
    compiled = compile('', 'const char *get_string(void) { return "native scam"; }')
    assert compiled.ok, compiled.log
    fn = next(f for f in split.functions if f.name == 'get_string')
    target = ANDROID.link_target(ANDROID.target_from_split(fn, symbols.resolve, False, 0), program)
    result = arm.link(compiled.obj, 'get_string', target, symbols, read)
    assert not result.exact and any('data' in p for p in result.problems)


def test_plt_calls_are_tied_to_the_import_the_stub_uses(linked):
    root, compile, obj, program, split, symbols, read = linked
    context = image(program)
    assert context.plt['external']
    compiled = compile('extern int other(int);', 'int call_external(int x) { return other(x); }')
    fn = next(f for f in split.functions if f.name == 'call_external')
    target = ANDROID.link_target(ANDROID.target_from_split(fn, symbols.resolve, False, 0), program)
    assert not arm.link(compiled.obj, 'call_external', target, symbols, read).exact


_EXTERNS = ('extern int external(int); extern int external_data; extern int local_fn(int); extern int use_only(int);'
            ' __attribute__((visibility("hidden"))) int hidden_fn(int);')


# #248: the original's dynamic slots (ABS32 against an import or a preemptible local, RELATIVE) are zero or an
# addend in the file, so each is compared by what it resolves to, and must be the candidate's pointer too.
@pytest.mark.parametrize('name,source,exact', [
    ('use_only', 'int (*only[])(int) = { external };\nint use_only(int i) { return only[i](i); }', True),
    ('use_only', 'int (*only[])(int) = { 0 };\nint use_only(int i) { return only[i](i); }', False),
    ('use_only', 'int (*only[])(int) = { local_fn };\nint use_only(int i) { return only[i](i); }', False),
    ('use_only_data', 'int *only_data[] = { &external_data };\nint use_only_data(int i) { return *only_data[i]; }',
     True),
    ('use_only_data', 'int *only_data[] = { 0 };\nint use_only_data(int i) { return *only_data[i]; }', False),
    ('use_mixed', 'int (*mixed[])(int) = { external, local_fn };\nint use_mixed(int i) { return mixed[i](i); }', True),
    ('use_mixed', 'int (*mixed[])(int) = { local_fn, external };\nint use_mixed(int i) { return mixed[i](i); }', False),
    ('use_mixed', 'int (*mixed[])(int) = { external, 0 };\nint use_mixed(int i) { return mixed[i](i); }', False),
    ('use_mixed', 'int (*mixed[])(int) = { external, use_only };\nint use_mixed(int i) { return mixed[i](i); }',
     False),
    ('use_hidden', 'int (*hidden_tab[])(int) = { hidden_fn, external };\nint use_hidden(int i) '
     '{ return hidden_tab[i](i); }', True),
    ('use_hidden', 'int (*hidden_tab[])(int) = { 0, external };\nint use_hidden(int i) { return hidden_tab[i](i); }',
     False),
    ('get_str', 'const char *strs[] = { "hi", "yo" };\nconst char *get_str(int i) { return strs[i]; }', True),
    ('get_str', 'const char *strs[] = { "hi", "yA" };\nconst char *get_str(int i) { return strs[i]; }', False),
    ('get_str', 'const char *strs[] = { "hi", 0 };\nconst char *get_str(int i) { return strs[i]; }', False),
])
@pytest.mark.parametrize('bss', [True, False])
def test_pointer_tables_are_judged_by_the_loaders_slots(linked, name, source, exact, bss):
    root, compile, obj, program, split, symbols, read = linked
    # a table of zeros lands in .bss by default, and in .data with -fno-zero-initialized-in-bss: both are checked
    compiled = compile(_EXTERNS, source if bss else source.replace('= {', '__attribute__((section(".data"))) = {', 1))
    assert compiled.ok, compiled.log
    fn = next(f for f in split.functions if f.name == name)
    target = ANDROID.link_target(ANDROID.target_from_split(fn, symbols.resolve, False, 0), program)
    result = arm.link(compiled.obj, name, target, symbols, read)
    assert result.exact == exact, result.problems


@pytest.mark.parametrize('skipped', [0x46C0, 0xBF00, 0xE7FD])  # mov r8, r8; nop; b .-2 (newer binutils)
def test_bfd_thumb_plt_entries_are_recorded_where_thumb_code_calls_them(skipped):
    """NDK ld.bfd: `bx pc; mov r8, r8` and then the ARM entry; Thumb callers BL to the first word (#248)."""
    def word(value):
        return value.to_bytes(4, 'little')
    plt = (word(skipped << 16 | 0x4778)  # 0x340: bx pc, and a half-word that never runs
           + word(0xE28FC600) + word(0xE28CCA01) + word(0xE5BCF020)  # 0x344: add ip, pc, #0; add ip, #0x1000; ldr pc
           + word(0xE28FC600) + word(0xE28CCA01) + word(0xE5BCF018))  # 0x350: an ARM-only entry (gold's shape)
    slots = {0x344 + 8 + 0x1000 + 0x20: ('external', None), 0x350 + 8 + 0x1000 + 0x18: ('other', None)}
    assert plt_entries(plt, 0x340, slots) == {'external': [0x344, 0x341], 'other': [0x350]}
    context = Image(program=plt, segments=[(0x340, 0, len(plt))])
    assert context.through_veneer(0x340) == 0x340  # the Thumb entry is the import's own address, not a veneer


@pytest.mark.parametrize('mode,extra', [('-marm', []), ('-mthumb', []), ('-marm', ['-mno-movt'])])
def test_movw_movt_references_and_defined_data_are_verified(tmp_path, mode, extra):
    if toolchains.installed('android-clang-3.5') is None:
        pytest.skip('needs pinned Android Clang 3.5')
    from io import BytesIO

    from elftools.elf.elffile import ELFFile
    flags = ['-O2', '-fno-pic', '-march=armv7-a', mode, *extra]
    cfg = compiler_config(tmp_path, {'compiler': {'toolchain': 'android-clang-3.5', 'flags': flags}})
    source = 'int datum = 7; int *address(void) { return &datum; }'
    compiled = compile_source(cfg, '', source)
    assert compiled.ok, compiled.log
    (tmp_path / 'input.o').write_bytes(compiled.obj)
    linker = toolchains.path('android-clang-3.5') / 'gcc/bin/arm-linux-androideabi-ld'
    subprocess.run(capped([str(linker), '-Ttext=0x1000', '-Tdata=0x8000', '-e', 'address',
                           str(tmp_path / 'input.o'), '-o', str(tmp_path / 'linked.elf')]),
                   check=True, capture_output=True, timeout=60)
    program = (tmp_path / 'linked.elf').read_bytes()
    linked = ELFFile(BytesIO(program))
    table = linked.get_section_by_name('.symtab')
    function = next(s for s in table.iter_symbols() if s.name == 'address')
    section = linked.get_section(function['st_shndx'])
    start = (function['st_value'] & ~1) - section['sh_addr']
    symbols = SymbolTable([Symbol(s.name, s['st_value'] & ~1 if s['st_info']['type'] == 'STT_FUNC' else s['st_value'],
                                  s['st_size'], 'func' if s['st_info']['type'] == 'STT_FUNC' else 'data')
                           for s in table.iter_symbols() if s.name and s['st_info']['type'] in ('STT_FUNC', 'STT_OBJECT')])
    target = arm.ArmTarget('address', function['st_value'] & ~1, section.data()[start:start + function['st_size']],
                           mode == '-mthumb', thumb2=True, image=image(program))
    assert arm.link(compiled.obj, 'address', target, symbols, target.image.read).exact
    changed = compile_source(cfg, '', source.replace('datum = 7', 'datum = 9'))
    result = arm.link(changed.obj, 'address', target, symbols, target.image.read)
    assert not result.exact and any('data' in message for message in result.problems)


# #248: a datum's end counts too. A shorter table, string or import table agrees with the original's start.
EXTENTS = '''extern int external(int);
int table[2] = { 1, 2 };
int zero_tail[3] = { 5 };
char text[] = "abcdef";
char word[4] = "abc";
int (*imports[2])(int) = { external, external };
int blank[4] = { 0 };
char label[] = "hi";
char *labels[] = { label };
static const int sizes[] = { 3, 4, 5 };
static const int others[] = { 6, 7, 8 };
int use_table(int i) { return table[i]; }
int use_zero_tail(int i) { return zero_tail[i]; }
int use_text(int i) { return text[i]; }
int use_word(int i) { return word[i]; }
int use_imports(int i) { return imports[i](i); }
int use_blank(int i) { return blank[i]; }
char *use_labels(int i) { return labels[i]; }
int use_sizes(int i) { return sizes[i]; }
int use_others(int i) { return others[i]; }
const char *use_literal(void) { return "a literal"; }
int use_switch(int i) { switch (i) { case 0: return 51; case 1: return 9; case 2: return 77; case 3: return 1234;
                                     case 4: return 8; case 5: return 99; } return 0; }
'''


@pytest.fixture(scope='module', params=['gold', 'bfd', 'lld', 'host-lld', 'arm-gnu'])
def extents(tmp_path_factory, request):
    return build(tmp_path_factory.mktemp(f'android-extents-{request.param}'), request.param, EXTENTS)


@pytest.fixture(scope='module')
def stripped(tmp_path_factory):
    """The same library as a release has it: exported names only, so nothing gives a static's size."""
    return build(tmp_path_factory.mktemp('android-stripped'), 'host-lld', EXTENTS, '--strip-all')


def judge(library, name, source, header='extern int external(int);'):
    root, compile, obj, program, split, symbols, read = library
    compiled = compile(header, source)
    assert compiled.ok, compiled.log
    fn = next(f for f in split.functions if f.name == name)
    target = ANDROID.link_target(ANDROID.target_from_split(fn, symbols.resolve, False, 0), program)
    return arm.link(compiled.obj, name, target, symbols, read)


USE = {name: next(line for line in EXTENTS.splitlines() if f' {name}(' in line or f'*{name}(' in line)
       for name in ('use_table', 'use_zero_tail', 'use_text', 'use_word', 'use_imports', 'use_blank', 'use_labels',
                    'use_sizes', 'use_literal')}
USE['use_switch'] = EXTENTS[EXTENTS.index('int use_switch'):]


@pytest.mark.parametrize('name,data,exact', [
    ('use_table', 'int table[2] = { 1, 2 };', True),
    ('use_table', 'int table[1] = { 1 };', False),
    ('use_table', 'int table[3] = { 1, 2, 5 };', False),
    ('use_table', 'int table[2] = { 1, 3 };', False),
    ('use_table', '__attribute__((common)) int table[2];', False),  # what an older compiler makes of `int table[2];`
    ('use_zero_tail', 'int zero_tail[3] = { 5 };', True),
    ('use_zero_tail', 'int zero_tail[1] = { 5 };', False),
    ('use_text', 'char text[] = "abcdef";', True),
    ('use_text', 'char text[] = "abc";', False),
    ('use_text', 'char text[3] = "abc";', False),  # no terminator: every byte it has agrees
    ('use_word', 'char word[4] = "abc";', True),
    ('use_word', 'char word[8] = "abc";', False),
    ('use_imports', 'int (*imports[2])(int) = { external, external };', True),
    ('use_imports', 'int (*imports[1])(int) = { external };', False),
    ('use_imports', 'int (*imports[2])(int) = { external };', False),
    ('use_blank', 'int blank[4] = { 0 };', True),
    ('use_blank', 'int blank[2] = { 0 };', False),
    ('use_labels', 'char label[] = "hi"; char *labels[] = { label };', True),
    ('use_labels', 'char label[] = "ho"; char *labels[] = { label };', False),  # the name is right, its data isn't
    ('use_labels', 'extern char label[]; char *labels[] = { label };', True),
    ('use_sizes', 'static const int sizes[] = { 3, 4, 5 };', True),
    ('use_sizes', 'static const int sizes[] = { 3, 4 };', False),
])
def test_a_datum_must_end_where_the_originals_does(extents, name, data, exact):
    result = judge(extents, name, f'{data}\n{USE[name]}')
    assert result.exact == exact, result.problems
    assert exact or result.problems  # the code is the same: it's the data that says no


@pytest.mark.parametrize('name,data,exact', [
    ('use_table', 'int table[2] = { 1, 2 };', True),  # exported, so its size is known
    ('use_table', 'int table[1] = { 1 };', False),
    ('use_literal', '', True),
    ('use_switch', '', True),
    ('use_sizes', 'static const int sizes[] = { 3, 4 };', False),
    # right, but nothing in the library can show it
    ('use_sizes', 'static const int sizes[] = { 3, 4, 5 };', False),
])
def test_a_stripped_librarys_data_matches_only_where_its_end_is_known(stripped, name, data, exact):
    assert not any(d.name == 'sizes' for d in stripped[4].data)
    result = judge(stripped, name, f'{data}\n{USE[name]}')
    assert result.exact == exact, result.problems


def test_data_whose_end_is_unknown_can_be_named_by_its_address(stripped):
    refused = judge(stripped, 'use_sizes', 'static const int sizes[] = { 3, 4, 5 };\n' + USE['use_sizes'])
    name = re.search(r'D_[0-9A-F]{8}', refused.problems[0])[0]
    by_name = (f'extern __attribute__((visibility("hidden"))) const int {name}[];\n'
               f'int use_sizes(int i) {{ return {name}[i]; }}')
    result = judge(stripped, 'use_sizes', by_name)
    assert result.exact, result.problems


def test_where_an_unnamed_datum_ends_is_known_only_before_zeros_or_a_symbol():
    program = bytes.fromhex('01000000 02000000 00000000 03000000')
    context = Image(program=program, segments=[(0x1000, 0, 16)], sections=[(0x1000, 0x1010, False)],
                    starts={0x1000, 0x100C})
    assert not context.blank_after(0x1004)  # a 2 follows
    assert context.blank_after(0x1008)  # zeros, then a symbol
    assert context.blank_after(0x100C) and context.blank_after(0x1010)
    context = Image(program=program, segments=[(0x1000, 0, 16)], sections=[(0x1000, 0x1010, False)],
                    starts={0x1000, 0x100C}, dynamic={0x1008: ('external', None)})
    assert not context.blank_after(0x1008)  # zeros in the file, a pointer once loaded


# GCC addresses a file's statics from their section's start (section anchors), so the relocation says neither which one
# the code reads nor that there is another. `.data` here is what GCC's assembler writes for `.LANCHOR0`.
ANCHORED = '''__asm__(".syntax unified\\n.data\\n.balign 4\\n.Lanchor%(id)s:\\n"
"low%(id)s: .word %(low)s\\n.type low%(id)s, %%object\\n.size low%(id)s, 4\\n"
"high%(id)s: .word %(high)s\\n.type high%(id)s, %%object\\n.size high%(id)s, 4\\n"
".text\\n.globl anchored\\n.type anchored, %%function\\n.thumb_func\\nanchored:\\n"
"ldr r0, .Lpool\\n.Lhere: add r0, pc\\nldr r0, [r0, #4]\\nbx lr\\n.balign 4\\n"
".Lpool: .word %(anchor)s - (.Lhere + 4)\\n.size anchored, . - anchored\\n");
'''


@pytest.mark.parametrize('low,high,exact', [(1, 2, True), (1, 3, False), (4, 2, False)])
def test_every_static_reached_from_a_sections_start_is_compared(tmp_path, low, high, exact):
    original = 'int before = 9;\n' + ANCHORED % dict(id=1, low=1, high=2, anchor='.Lanchor1')
    library = build(tmp_path, 'host-lld', original)
    result = judge(library, 'anchored', ANCHORED % dict(id=1, low=low, high=high, anchor='.data'))
    assert result.exact == exact, result.problems


TAIL = '''__attribute__((visibility("hidden"))) int first_dest(int x) { return x + 1; }
__attribute__((visibility("hidden"))) int second_dest(int x) { return x + 2; }
__asm__(".syntax unified\\n.text\\n.globl tail\\n.type tail, %%function\\n.thumb_func\\ntail:\\n"
        "cmp r0, #0\\n%s\\nmovs r0, #0\\nbx lr\\n.size tail, . - tail\\n");
'''


# The conditional B.W (T3): older LLVM gives it the unconditional form's relocation (30), others its own (51).
@pytest.mark.parametrize('kind', [arm.R_ARM_THM_JUMP24, arm.R_ARM_THM_JUMP19])
@pytest.mark.parametrize('branch,exact', [('bne.w first_dest', True), ('beq.w first_dest', False),
                                          ('bne.w second_dest', False), ('b.w first_dest', False)])
def test_a_conditional_tail_branch_keeps_its_condition_and_destination(tmp_path, kind, branch, exact):
    from io import BytesIO

    from elftools.elf.elffile import ELFFile
    library = build(tmp_path, 'host-lld', TAIL % 'bne.w first_dest')
    compile = library[1]
    compiled = compile('', TAIL % branch)
    assert compiled.ok, compiled.log
    obj = bytearray(compiled.obj)
    section = ELFFile(BytesIO(compiled.obj)).get_section_by_name('.rel.text')
    for index, rel in enumerate(section.iter_relocations()):
        if rel['r_info_type'] == arm.R_ARM_THM_JUMP19:
            obj[section['sh_offset'] + 8 * index + 4] = kind
    fn = next(f for f in library[4].functions if f.name == 'tail')
    target = ANDROID.link_target(ANDROID.target_from_split(fn, library[5].resolve, False, 0), library[3])
    result = arm.link(bytes(obj), 'tail', target, library[5], library[6])
    assert result.exact == exact, result.problems


def test_a_backward_conditional_branch_decodes():
    # bne.w to itself, and to the next instruction
    assert thumb_branch(bytes.fromhex('7ff4feaf'), 0x2000)[0] == 0x2000
    assert thumb_branch(bytes.fromhex('40f00080'), 0x2000)[0] == 0x2004
    assert thumb_branch(bytes.fromhex('bff35f8f'), 0x2000) is None  # dmb sy: condition 111x isn't a branch
