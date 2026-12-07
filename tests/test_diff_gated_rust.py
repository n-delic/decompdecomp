"""The repair library's Rust router (`diff_gated_repairs.proposals`, decomp-repair) answers what app/diff_gated_repairs.py does.

The Rust search's first phase runs the saved-draft and draft-restart passes with the library's port of this router
(rust_permuter.diff_gated_first), so the two must make the same candidates in the same order: the pass judges the first two of
a saved draft's repairs and climbs from the first that improves. The cases are the library's recorded corpus inputs (made-up C,
tests/golden/diff_gated_router_cases.json.gz: source, name, header, rows, asm) for every family the Rust router runs; each is
routed as IDO 7.1 and EGCS (whole paths, ported) and as KMC GCC (the measured prefix both share, ported; the rest still the
app's).
The Python side runs with DECOMP_RUST_CORE=0, its own Python families. Skips without the engine library or with one from before
the router."""
import gzip
import json
from pathlib import Path

import pytest

from decompnet.app import diff_gated_repairs, permuter_focus, rust_permuter

CASES = Path(__file__).parent / 'golden' / 'diff_gated_router_cases.json.gz'


@pytest.fixture(scope='module')
def library():
    if rust_permuter.library_call('diff_gated_repairs.covers', 'mips', 'ido-7.1') is not True:
        pytest.skip("the repair library's engine (with diff_gated_repairs) is not built")


def _pairs(answer):
    return None if answer is None else [tuple(item['t'] if isinstance(item, dict) else item) for item in answer]


def _cases():
    return json.loads(gzip.decompress(CASES.read_bytes()))


def test_the_corpus_reaches_each_family_the_rust_router_runs():
    families = {case['from'].split('.')[0] for case in _cases()}
    assert len(_cases()) > 400 and {'measured_adjacent_field_stores', 'measured_kmc_flow', 'measured_ido_byte_cursor'} <= families


def test_the_rust_router_makes_the_python_routers_candidates_in_its_order(library, monkeypatch):
    monkeypatch.setenv('DECOMP_RUST_CORE', '0')
    differ, fired = [], 0
    for case in _cases():
        rows = [tuple(row) for row in case['rows']]
        given = (case['source'], case['name'], case['header'], 'mips')
        python = diff_gated_repairs.proposals(*given, 'ido-7.1', rows, case['asm'], flags=('-O2',))
        rust = _pairs(rust_permuter.library_call('diff_gated_repairs.proposals', *given, 'ido-7.1', rows, case['asm'], ['-O2']))
        egcs = diff_gated_repairs.proposals(*given, 'gcc-egcs-1.1.2', rows, case['asm'], flags=('-O2',))
        rust_egcs = _pairs(rust_permuter.library_call('diff_gated_repairs.proposals', *given, 'gcc-egcs-1.1.2', rows, case['asm'],
                                                      ['-O2']))
        kept = [row for row in permuter_focus.normalized(rows) if len(row) == 3]
        prefix = (diff_gated_repairs._measured_prefix(*given, 'gcc-2.7.2-kmc', kept, case['asm'], ('-O2',), None)
                  if any(marker != ' ' for marker, _, _ in kept) else [])
        rust_prefix = _pairs(rust_permuter.library_call('diff_gated_repairs.measured_prefix', *given, 'gcc-2.7.2-kmc', rows,
                                                        case['asm'], ['-O2']))
        fired += bool(python) + bool(prefix)
        if ([tuple(p) for p in python] != rust or [tuple(p) for p in prefix] != rust_prefix
                or [tuple(p) for p in egcs] != rust_egcs):
            differ.append(case['from'])
    assert not differ, f'{len(differ)} cases differ, first from {differ[:5]}'
    assert fired > 200, 'the corpus makes candidates on both paths'


def test_all_gated_toolchains_are_covered(library):
    rows = [('i', 'addiu $sp, $sp, -40', 'addiu $sp, $sp, -32')]
    assert rust_permuter.diff_gated_covers('mips', 'ido-7.1') and rust_permuter.diff_gated_covers('mips', 'gcc-2.8.1')
    assert rust_permuter.diff_gated_covers('mips', 'gcc-egcs-1.1.2') and rust_permuter.diff_gated_covers('mips', 'ido-5.3')
    if rust_permuter.diff_gated_covers('mips', 'gcc-2.7.2-kmc'):
        assert rust_permuter.library_call('diff_gated_repairs.proposals', 'int f(void) {}', 'f', '', 'mips',
                                          'gcc-2.7.2-kmc', rows, '', []) is not None


def test_kmc_full_proposals_matches_python_router(library, monkeypatch):
    from decompnet.compiler import MAX_SOURCE_BYTES

    if not rust_permuter.diff_gated_covers('mips', 'gcc-2.7.2-kmc'):
        pytest.skip("the repair library's engine predates full KMC GCC diff_gated_repairs.proposals")
    monkeypatch.setenv('DECOMP_RUST_CORE', '0')
    differ, fired = [], 0
    for case in _cases():
        rows = [tuple(row) for row in case['rows']]
        given = (case['source'], case['name'], case['header'], 'mips', 'gcc-2.7.2-kmc', rows, case['asm'] or '')
        for big_endian in (False, True):
            python = diff_gated_repairs.proposals(*given, flags=('-O2',), big_endian=big_endian)
            raw = rust_permuter.library_call('diff_gated_repairs.proposals', *given, ['-O2'], MAX_SOURCE_BYTES, big_endian)
            assert raw is not None, f'diff_gated_repairs.proposals handed back on {case["from"]}'
            rust = _pairs(raw)
            fired += bool(rust)
            if [tuple(p) for p in python] != rust:
                differ.append((case['from'], big_endian))
    assert not differ, f'{len(differ)} KMC full cases differ, first {differ[:5]}'
    assert fired > 200, 'the corpus makes candidates in full KMC GCC proposals'


def test_egcs_stages_squared_terms_when_only_float_registers_differ(library, monkeypatch):
    monkeypatch.setenv('DECOMP_RUST_CORE', '0')
    source = 'float f(float *p) {\n    float x;\n    float y;\n    x = p[0];\n    y = p[1];\n    return x * x + y * y;\n}\n'
    for rows in ([('r', 'mul.s $f0, $f12, $f12', 'mul.s $f2, $f12, $f12')], [('r', 'mul.s $f0, $f12, $f12', 'add.s $f0, $f12, $f12')]):
        python = diff_gated_repairs.proposals(source, 'f', '', 'mips', 'gcc-egcs-1.1.2', rows, '', flags=('-O2',))
        rust = _pairs(rust_permuter.library_call('diff_gated_repairs.proposals', source, 'f', '', 'mips', 'gcc-egcs-1.1.2', rows, '',
                                                 ['-O2']))
        assert [tuple(p) for p in python] == rust
    staged = _pairs(rust_permuter.library_call('diff_gated_repairs.proposals', source, 'f', '', 'mips', 'gcc-egcs-1.1.2',
                                               [('r', 'mul.s $f0, $f12, $f12', 'mul.s $f2, $f12, $f12')], '', []))
    assert any(family == 'staged_squared_terms' for family, _ in staged)


def test_kmc_library_blocks_matches_python_router(library, monkeypatch):
    from decompnet.compiler import MAX_SOURCE_BYTES

    probe = rust_permuter.library_call('diff_gated_repairs.kmc_library_blocks', 'int f(void) {}', 'f', '', 'mips',
                                       'gcc-2.7.2-kmc', [('i', 'addiu $sp, $sp, -40', 'addiu $sp, $sp, -32')], '', ['-O2'],
                                       MAX_SOURCE_BYTES, False)
    if probe is None:
        pytest.skip("the repair library's engine predates diff_gated_repairs.kmc_library_blocks")
    monkeypatch.setenv('DECOMP_RUST_CORE', '0')
    differ, fired = [], 0
    for case in _cases():
        rows = [tuple(row) for row in case['rows']]
        given = (case['source'], case['name'], case['header'], 'mips', 'gcc-2.7.2-kmc', rows, case['asm'] or '')
        for big_endian in (False, True):
            python = diff_gated_repairs.proposals(*given, flags=('-O2',), big_endian=big_endian)
            raw = rust_permuter.library_call('diff_gated_repairs.kmc_library_blocks', *given, ['-O2'], MAX_SOURCE_BYTES, big_endian)
            assert isinstance(raw, list) and len(raw) == 4, f'kmc_library_blocks handed back on {case["from"]}'
            blocks = [_pairs(block) for block in raw]
            fired += any(blocks)
            routed = diff_gated_repairs.proposals(*given, flags=('-O2',), big_endian=big_endian, _kmc_library_done=blocks)
            if [tuple(p) for p in python] != [tuple(p) for p in routed]:
                differ.append((case['from'], big_endian))
    assert not differ, f'{len(differ)} KMC cases differ, first {differ[:5]}'
    assert fired > 200, 'the corpus makes candidates in kmc_library_blocks'
