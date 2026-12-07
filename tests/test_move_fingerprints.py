"""A function's register moves point the deep pass at the compiler that built it (move_fingerprints)."""
import io
import tempfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from decompnet import toolchains
from decompnet.app import deep_profiles, move_fingerprints

KMC = ('gcc-2.7.2-kmc', ['-G0', '-mips3', '-mgp32', '-mfp32', '-O2'])
CFG = {'platform': 'n64', 'compiler': {'toolchain': KMC[0], 'flags': KMC[1]}}


def words(*ws):
    return b''.join(w.to_bytes(4, 'big') for w in ws)


def test_moves_are_read_from_the_code():
    JR_RA, NOP = 0x03E00008, 0
    assert move_fingerprints.moves(words(0x00801025, JR_RA, NOP), True) == 'or'  # or v0, a0, zero
    assert move_fingerprints.moves(words(0x00801021, JR_RA, NOP), True) == 'addu'  # addu v0, a0, zero
    assert move_fingerprints.moves(words(0x00801025, 0x00A01821, JR_RA, NOP), True) is None  # both
    assert move_fingerprints.moves(words(JR_RA, NOP), True) is None  # none


def test_no_target_or_no_project_adds_nothing():
    own = {'toolchain': KMC[0], 'flags': KMC[1]}
    assert move_fingerprints.profiles(None, {'big_endian': 1}, CFG, {'target': b''}, own) == []
    net = SimpleNamespace(cfg=lambda p: CFG, compiler_profile_usage=lambda p: [])
    # (deep_profiles' callers without a project row keep their old behaviour)
    assert deep_profiles.selected(net, {}, 1, {'name': 'f', 'vram': 0x80000100, 'rom_offset': 10,
                                               'target': words(0x00801025)}) == [{'toolchain': KMC[0], 'flags': KMC[1]}]


def _ido_code(source):
    from elftools.elf.elffile import ELFFile

    from decompnet import consoles
    from decompnet.compiler import compile_source
    from decompnet.project import compiler_config
    with tempfile.TemporaryDirectory() as work:
        cfg = compiler_config(Path(work), {'compiler': {'toolchain': 'ido-5.3',
                                                        'flags': consoles.default_flags(CFG, 'ido-5.3')}})
        result = compile_source(cfg, '', source)
        assert result.ok, result.log
        return ELFFile(io.BytesIO(result.obj)).get_section_by_name('.text').data()


def test_an_ido_function_in_a_gcc_game_gets_an_ido_probe():
    if not (toolchains.installed(KMC[0]) and toolchains.installed('ido-5.3')):
        pytest.skip('Pinned KMC and IDO compilers are not installed; never download them here.')
    assert move_fingerprints.compiler_moves(*KMC, True) == 'addu'
    # homemade C built with IDO stands for the library function: its moves are `or`
    code = _ido_code('extern int g(int, int);\nint f(int a, int b) { return g(b, a) + a; }\n')
    assert move_fingerprints.moves(code, True) == 'or'
    net = SimpleNamespace(cfg=lambda p: CFG, compiler_profile_usage=lambda p: [])
    fn = {'name': 'f', 'vram': 0x80000100, 'rom_offset': 10, 'target': code}
    chosen = deep_profiles.selected(net, {'big_endian': 1}, 1, fn)
    assert chosen[0] == {'toolchain': KMC[0], 'flags': KMC[1]}
    assert any(p['toolchain'].startswith('ido') for p in chosen[1:])
    # a GCC function gets none
    gcc_fn = {**fn, 'target': words(0x00801021, 0x03E00008, 0)}
    assert deep_profiles.selected(net, {'big_endian': 1}, 1, gcc_fn) == [{'toolchain': KMC[0], 'flags': KMC[1]}]


def test_a_function_without_moves_takes_its_neighbours_way():
    OR, ADDU, JR_RA, NOP = 0x00801025, 0x00801021, 0x03E00008, 0
    rows = {'before': [{'target': words(JR_RA, NOP)}, {'target': words(OR, JR_RA, NOP)}],
            'after': [{'target': words(OR, JR_RA, NOP)}]}
    store = SimpleNamespace(all=lambda query, *args: rows['before' if 'vram<' in query else 'after'])
    net = SimpleNamespace(project_store=lambda pid: store)
    fn = {'vram': 0x80000100, 'target': words(JR_RA, NOP)}
    assert move_fingerprints._neighbours(net, {'id': 1}, fn, True) == 'or'
    rows['after'] = [{'target': words(ADDU, JR_RA, NOP)}]
    assert move_fingerprints._neighbours(net, {'id': 1}, fn, True) is None  # the sides disagree
    assert move_fingerprints._neighbours(None, {}, fn, True) is None


LBU_T6_1_A1, SRA_T7_T6_6, ANDI_T8_T7_3 = 0x90AE0001, 0x000E7983, 0x31F80003  # lbu/sra/andi from a real IDO unpacker's shape
SRL_T7_T6_6, NOP, ADDIU_T6 = 0x000E7982, 0, 0x25CE0001  # srl t7,t6,6 / nop / addiu t6,t6,1


def test_a_shifted_loaded_byte_is_read_from_the_code():
    # lbu t6,1(a1); sra t7,t6,6; andi t8,t7,3: what IDO writes and no GCC does
    assert move_fingerprints.shifted_loads(words(LBU_T6_1_A1, SRA_T7_T6_6, ANDI_T8_T7_3), True) == 1
    # the same through a scheduler's gap, and twice
    assert move_fingerprints.shifted_loads(
        words(LBU_T6_1_A1, NOP, NOP, SRA_T7_T6_6, LBU_T6_1_A1, SRA_T7_T6_6), True) == 2
    # GCC's srl, a shift of something else, a reload or an overwrite in between, and nothing at all
    assert move_fingerprints.shifted_loads(words(LBU_T6_1_A1, SRL_T7_T6_6), True) == 0
    assert move_fingerprints.shifted_loads(words(LBU_T6_1_A1, NOP, NOP, NOP, NOP, SRA_T7_T6_6), True) == 0
    assert move_fingerprints.shifted_loads(words(LBU_T6_1_A1, ADDIU_T6, SRA_T7_T6_6), True) == 0
    assert move_fingerprints.shifted_loads(words(SRA_T7_T6_6, ANDI_T8_T7_3), True) == 0
    assert move_fingerprints.shifted_loads(b'', True) == 0
    # a little-endian reading of the same bytes is another function
    little = b''.join(w.to_bytes(4, 'little') for w in (LBU_T6_1_A1, SRA_T7_T6_6))
    assert move_fingerprints.shifted_loads(little, False) == 1


def test_a_byte_unpacker_without_moves_gets_an_ido_probe():
    if not (toolchains.installed(KMC[0]) and toolchains.installed('ido-5.3')):
        pytest.skip('Pinned KMC and IDO compilers are not installed; never download them here.')
    assert move_fingerprints.compiler_extracts(*KMC) is False  # KMC folds it to srl
    assert move_fingerprints.compiler_extracts('ido-5.3', list(__import__('decompnet').consoles.default_flags(CFG, 'ido-5.3'))) is True
    # homemade C built with IDO: no register move in it, only bit fields read out of bytes
    code = _ido_code('void f(unsigned char *p, short *h) { h[0] = (p[1] >> 6) & 3; h[1] = (p[2] >> 3) & 0x1F; }\n')
    assert move_fingerprints.moves(code, True) is None
    assert move_fingerprints.shifted_loads(code, True) >= 2
    net = SimpleNamespace(cfg=lambda p: CFG, compiler_profile_usage=lambda p: [])
    fn = {'name': 'f', 'vram': 0x80000100, 'rom_offset': 10, 'target': code}
    chosen = deep_profiles.selected(net, {'big_endian': 1}, 1, fn)
    assert chosen[0] == {'toolchain': KMC[0], 'flags': KMC[1]}
    assert any(p['toolchain'].startswith('ido') for p in chosen[1:])
    # the same bytes built with KMC itself add nothing
    gcc_fn = {**fn, 'target': words(0x03E00008, 0)}
    assert [p for p in deep_profiles.selected(net, {'big_endian': 1}, 1, gcc_fn) if p['toolchain'].startswith('ido')] == []


def test_a_kept_condition_copy_is_read_from_the_code():
    SLTU_T6_V1, BEQZ_T6, MOVE_V1_T6, BEQL_V1 = 0x0003702B, 0x11C00009, 0x01C01825, 0x50600009
    SLTU_V1_V1 = 0x0003182B
    # sltu t6,zero,v1; beqz t6; move v1,t6: IDO 5.3's `a && b`
    assert move_fingerprints.kept_condition_copies(words(SLTU_T6_V1, BEQZ_T6, MOVE_V1_T6), True) == 1
    # IDO 7.1's sltu v1,zero,v1; beql v1, and a slot that copies something else
    assert move_fingerprints.kept_condition_copies(words(SLTU_V1_V1, BEQL_V1, 0), True) == 0
    assert move_fingerprints.kept_condition_copies(words(SLTU_T6_V1, BEQZ_T6, 0), True) == 0
    assert move_fingerprints.kept_condition_copies(b'', True) == 0


def test_an_ido53_accessor_in_an_ido71_game_gets_an_ido53_probe():
    from decompnet import consoles
    if not (toolchains.installed('ido-7.1') and toolchains.installed('ido-5.3')):
        pytest.skip('Pinned IDO compilers are not installed; never download them here.')
    ido71 = {'platform': 'n64', 'compiler': {'toolchain': 'ido-7.1', 'flags': []}}
    own = list(consoles.default_flags(ido71, 'ido-7.1'))
    cfg = {'platform': 'n64', 'compiler': {'toolchain': 'ido-7.1', 'flags': own}}
    assert move_fingerprints.compiler_keeps_condition('ido-7.1', own) is False
    # homemade C built with IDO 5.3: a flag tested and a check called, the kept copy in the slot
    code = _ido_code('extern int g(void *);\nunsigned char f(unsigned char *p) { return p[0x10] && g(p + 0x20); }\n')
    assert move_fingerprints.kept_condition_copies(code, True) == 1
    net = SimpleNamespace(cfg=lambda p: cfg, compiler_profile_usage=lambda p: [])
    fn = {'name': 'f', 'vram': 0x80000100, 'rom_offset': 10, 'target': code}
    chosen = deep_profiles.selected(net, {'big_endian': 1}, 1, fn)
    assert chosen[0] == {'toolchain': 'ido-7.1', 'flags': own}
    assert any(p['toolchain'] == 'ido-5.3' for p in chosen[1:])
