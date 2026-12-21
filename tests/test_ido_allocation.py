"""uopt's own allocation table for IDO candidates (app/ido_allocation.py, compiler_passes): its -zdbug listings
parsed and named from the candidate's declarations. The fixtures are a homemade non-leaf function's listings from
RetroReversing/ido-static-recomp's listing build (IDO 7.1 -O2 -mips2 -G 0 -non_shared)."""
from pathlib import Path

import pytest

from decompnet import toolchains
from decompnet.app import ido_allocation, ido_stages

GOLDEN = Path(__file__).parent / 'golden' / 'ido_allocation'


def _read(name):
    return (GOLDEN / name).read_text()


def test_the_live_ranges_carry_uopts_priority_size_and_register():
    ranges = {r['bit']: r for r in ido_allocation.live_ranges(_read('call.zdbug5.txt'))}
    k = ranges[12]  # the loop counter: 31 weighted uses (1 before the loop, 3 in it x10) over a size of 2
    assert (k['priority'], k['size'], k['uses'], k['reg']) == (15.5, 2, 4, 14)
    assert ranges[33]['const'] == '10' and ranges[33]['reg'] == 16
    assert ranges[2]['reg'] == -1 and ranges[2]['priority'] < 0


def test_the_colouring_order_and_registers():
    order = ido_allocation.colour_order(_read('call.zdbug6.txt'))
    assigned = [(bit, reg) for bit, kind, reg in order if kind]
    assert assigned[:3] == [(12, 14), (6, 15), (33, 16)]
    assert (34, None, -1) in order


def test_frame_names_follow_cfes_layout():
    source = '''int f(char c, short sh, double d, int n) {
    char a;
    int b;
    short e;
    double g;
    int arr[3];
    int z;
    a = c;
    { int inner = z; z += inner; }
    return z;
}'''
    names = ido_allocation.frame_names(source, 'f')
    # measured: cfe put these at exactly these offsets (the listing's isvar slots)
    assert {k: v for k, v in names.items() if len(k) == 2} == {
        ('P', 3): 'c', ('P', 0): 'c', ('P', 6): 'sh', ('P', 4): 'sh', ('P', 8): 'd', ('P', 16): 'n',
        ('M', -1): 'a', ('M', -8): 'b', ('M', -10): 'e', ('M', -24): 'g', ('M', -36): 'arr', ('M', -40): 'z',
        ('M', -44): 'inner'}
    assert ido_allocation.describe((1, 0), {(1, 0): ('var', 'M', -32)}, names) == 'arr+4 (local -32)'


def test_a_declaration_of_unknown_size_stops_the_naming():
    names = ido_allocation.frame_names('void f(void) {\n    int a;\n    Mystery m;\n    int b;\n}', 'f')
    assert names == {('M', -4): 'a'}
    sized = ido_allocation.frame_names('void f(void) {\n    int a;\n    u8 m;\n    int b;\n}', 'f',
                                       'typedef unsigned char u8;')
    assert sized == {('M', -4): 'a', ('M', -5): 'm', ('M', -12): 'b'}


def test_the_table_names_each_value_in_uopts_order():
    text = ido_allocation.table(_read('call.zdbug5.txt'), _read('call.zdbug6.txt'), _read('call.c'), 'f')
    lines = text.split('\n')
    assert lines[1].strip().startswith('1. k (local -12) -> $s0  (priority 15.5')
    assert lines[2].strip().startswith('2. y (local -8) -> $s1')
    assert 'the constant 10 -> $s2' in lines[3] and '(a * 3) -> $s0' in lines[4]
    assert 'Left in memory' in text and 'a (argument word 0): priority -0.5' in text


def test_only_the_functions_own_part_of_a_listing_is_read():
    listing = (' * *    0. 24 SECONDS IN LOCAL OPTIMIZATION OF other\nother stuff\n'
               ' * *    0. 24 SECONDS IN LOCAL OPTIMIZATION OF f\nmine\n * *    0. 1 SECONDS IN global coloring of f\n'
               'more of mine\n * *    0. 24 SECONDS IN LOCAL OPTIMIZATION OF later\nlater stuff')
    part = ido_stages.procedure(listing, 'f')
    assert 'mine' in part and 'more of mine' in part and 'other stuff' not in part and 'later stuff' not in part


def test_without_the_listing_build_the_tool_says_how_to_get_it(monkeypatch):
    class Cfg:
        cmd = ['cc', '-c', '-O2']

    monkeypatch.setattr(ido_stages, 'listing_tool', lambda tid: None)
    note = ido_stages._allocation(Cfg(), 'ido-7.1', '', '', 'f', None)['allocation_note']
    assert 'Compilers & tools' in note and 'IDO 7.1 allocation listing' in note


def test_no_table_where_uopt_does_not_run():
    assert ido_stages.optimizes(['cc', '-c', '-O2', '-mips2'])
    assert ido_stages.optimizes(['cc', '-O2', '-g3'])
    assert not ido_stages.optimizes(['cc', '-c', '-O1'])
    assert not ido_stages.optimizes(['cc', '-O2', '-g'])
    assert not ido_stages.optimizes(['cc', '-O3', '-O1'])


@pytest.mark.parametrize('compiler', ['ido-7.1', 'ido-5.3'])
def test_a_real_listing_build_gives_the_same_code_and_its_table(tmp_path, compiler):
    if not toolchains.installed(compiler) or not ido_stages.listing_tool(compiler):
        pytest.skip(f'{compiler} or its listing build is not installed')
    profile = {'toolchain': compiler, 'flags': ['-O2', '-mips2', '-G', '0', '-non_shared']}
    result = ido_stages.diagnose(profile, '', _read('call.c'), 'f', root=tmp_path)
    assert result['output_unchanged'], result
    assert '1. k (local -12) -> $s0' in result['allocation'], result.get('allocation_note')
