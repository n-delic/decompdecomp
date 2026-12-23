"""Source changes that only match together with -g reach the judge as pairs (app/debug_pairs.py)."""
import hashlib
from types import SimpleNamespace

import pytest

from decompnet.app import debug_pairs
from decompnet.app import matching_preflight as preflight
from decompnet.app.engine.compilers import CompilerMixin
from decompnet.store import IN_MEMORY, Store

SAVED = '''void *f(float *a) {
    do {
    float zero = 0.0f;
    a[0] = zero;
    } while (0);
    return a;
}'''
OWN = {'toolchain': 'gcc-example', 'flags': ['-O2']}
VARIANTS = CompilerMixin.debug_flag_variants


@pytest.fixture(autouse=True)
def installed_current_toolchain(monkeypatch):
    monkeypatch.setattr(preflight.toolchains, 'installed', lambda tid: {'fingerprint': 'pinned'})


@pytest.fixture
def library(monkeypatch):
    """The library's children by module name, without its built Rust library."""
    children = {}
    for name in ('_library', '_package'):
        monkeypatch.setattr(debug_pairs, name, lambda module, context: list(children.get(module, ())))
    return children


def function(**extra):
    return {'id': 1, 'name': 'f', 'status': 'open', 'best_source': SAVED, 'best_score': 60, 'vram': 4096, 'size': 24,
            'n_insns': 6,
            'unit': '', 'asm': '', **extra}


def test_the_opened_fence_is_paired_with_each_other_debug_variant(library):
    net = SimpleNamespace(debug_flag_variants=VARIANTS)
    pairs = debug_pairs.probes(net, {'arch': 'mips'}, function(), OWN, '')
    assert [flags for flags, _ in pairs] == [['-O2', '-g'], ['-O2', '-g3']]
    assert all('while (0)' not in source for _, source in pairs)


PADDED = 'add.s $f0, $f2, $f4\n/* 4 80000004 00000000 */  nop\nmul.s $f0, $f0, $f6\n'
UNFILLED = 'glabel f\n    addiu      $sp, $sp, 0x18\n    jr         $ra\n     nop\nendlabel f\n'


def test_the_marks_of_g_in_the_target():
    assert debug_pairs.wants_g(PADDED) and debug_pairs.wants_g(UNFILLED)
    assert not debug_pairs.wants_g('mul.s $f0, $f2, $f4\nnop\nmul.s $f0, $f0, $f6\n')
    assert not debug_pairs.wants_g('jr $ra\n addiu $sp, $sp, 0x18\n')
    # a store that would fit the empty slot of the jump after it, and a load delay nothing needs
    assert debug_pairs.wants_g('sw $zero, 0x4($a0)\nj .L80001000\n nop\n')
    assert not debug_pairs.wants_g('j .L80001000\n sw $zero, 0x4($a0)\n')
    assert debug_pairs.wants_g('ori $at, $at, 0x6666\nmtc1 $at, $fa0\nnop\nlwc1 $fv0, 0x4($a0)\n')
    assert not debug_pairs.wants_g('mtc1 $at, $fv0\nnop\nc.lt.s $fv0, $fa0\n')
    assert not debug_pairs.wants_g('mtc1 $a0, $fv1f\nnop\nc.eq.d $fv1, $fv0\n')  # (the double's other half)


def test_library_children_are_judged_under_g(library):
    library[debug_pairs.VOID_RULE] = ['void f(void) {}']
    library['debug_nop_line_layout'] = ['layout one', 'layout two']
    library['reload_temp_inline'] = ['inlined']
    net = SimpleNamespace(debug_flag_variants=VARIANTS)
    fn = function(best_source='short f(void) {}', asm=PADDED)
    pairs = debug_pairs.probes(net, {'arch': 'mips'}, fn, OWN, '')
    assert {tuple(flags) for flags, _ in pairs} == {('-O2', '-g')}
    assert [text for _, text in pairs] == ['void f(void) {}', 'layout one', 'inlined', 'layout two']  # a family each in turn
    # a target without the marks only gets what needs none
    assert [text for _, text in debug_pairs.probes(net, {'arch': 'mips'}, function(best_source='short f(void) {}'),
                                                   OWN, '')] == ['void f(void) {}']
    # under its own -g the ordinary lanes already run the rule
    own = {'toolchain': 'gcc-example', 'flags': ['-O2', '-g']}
    assert 'void f(void) {}' not in [text for _, text in debug_pairs.probes(net, {'arch': 'mips'}, fn, own, '')]


def test_a_neighbour_built_with_g_counts_as_the_mark(library, monkeypatch):
    library['reload_temp_inline'] = ['inlined']
    net = SimpleNamespace(debug_flag_variants=VARIANTS)
    fn = function(best_source='short f(void) {}')
    assert debug_pairs.probes(net, {'arch': 'mips'}, fn, OWN, '') == []
    monkeypatch.setattr('decompnet.app.profile_hypotheses.neighbours', lambda *a: [['-O2', '-g']])
    assert debug_pairs.probes(net, {'arch': 'mips'}, fn, OWN, '') == [(['-O2', '-g'], 'inlined')]


def test_the_pairs_are_bounded(library):
    for module in (*debug_pairs.LIBRARY, *debug_pairs.PACKAGE):
        library[module] = [f'{module} {index}' for index in range(50)]
    net = SimpleNamespace(debug_flag_variants=VARIANTS)
    pairs = debug_pairs.probes(net, {'arch': 'mips'}, function(asm=UNFILLED), OWN, '')
    assert len(pairs) == debug_pairs.MAX_PAIRS


def test_ido_has_no_debug_pairs(library):
    net = SimpleNamespace(debug_flag_variants=VARIANTS)
    assert debug_pairs.probes(net, {'arch': 'mips'}, function(), {'toolchain': 'ido-5.3', 'flags': ['-O2']}, '') == []


def stub(exact_flags, exact_source):
    calls, suggested = [], []
    fn = function()
    proj = {'id': 1, 'slug': 'game', 'arch': 'mips'}

    def judge(proj, fn, toolchain, flags, source):
        calls.append((flags, source))
        exact = flags == exact_flags and exact_source(source)
        return exact, SimpleNamespace(score=0 if exact else 60), ''

    net = SimpleNamespace(fork_slug=lambda s: None, is_rom=lambda p: True,
                          cfg=lambda p: {'compiler': OWN}, project_row=lambda s: proj, _function=lambda *a: fn,
                          flag_variants=lambda *a: [['-O1'], ['-O3']], debug_flag_variants=VARIANTS,
                          _comparison_digest=lambda p, f, s, c: hashlib.sha256(repr((s, c)).encode()).hexdigest(),
                          _judge_with=judge, auto_adjusts=lambda p: False, apply_function_compiler=lambda *a: None,
                          local_agent=lambda n: (object(), None), suggest=lambda *a, **k: suggested.append(k))
    store = Store(IN_MEMORY)
    net.store = store
    net.project_store = lambda _: store
    return net, proj, fn, calls, suggested


@pytest.mark.parametrize('only_pairs', [False, True])
def test_preflight_finds_the_match_neither_half_shows(library, only_pairs):
    net, proj, fn, calls, suggested = stub(['-O2', '-g'], lambda source: 'while (0)' not in source)
    result = preflight.run(net, proj, fn, only_pairs=only_pairs)
    assert result['best']['exact'] and result['tested'] == 2  # the saved C, then the pair
    assert suggested[0]['flags'] == '-O2 -g' and 'while (0)' not in suggested[0]['source']


def test_the_pairs_alone_do_not_sweep_the_flags(library):
    net, proj, fn, calls, _ = stub([], lambda source: False)
    preflight.run(net, proj, fn, only_pairs=True)
    assert [flags for flags, _ in calls] == [['-O2'], ['-O2', '-g'], ['-O2', '-g3']]
    before = len(calls)
    preflight.run(net, proj, fn)  # the full sweep keeps the pairs' verdicts
    assert not any(source != SAVED for _, source in calls[before:])


def test_the_compound_operand_split_is_paired_with_g(library):
    library['compound_operand_split'] = ['split']
    net = SimpleNamespace(debug_flag_variants=VARIANTS)
    pairs = debug_pairs.probes(net, {'arch': 'mips'}, function(best_source='short f(void) {}', asm=PADDED), OWN, '')
    assert (['-O2', '-g'], 'split') in pairs


def test_a_nop_after_mtc1_is_a_mark_of_g():
    assert debug_pairs.wants_g('lui $at, 0x3F80\nmtc1 $at, $f0\nnop\nswc1 $f0, 0($a0)\n')
    assert debug_pairs.wants_g('mtc1 $zero, $f0\n nop\n')


def test_the_preflight_judges_a_far_c_with_g_when_the_target_shows_it(library):
    """A score of 2000 was never `promising`, so -g waited behind every optimisation level."""
    for asm, first in ((UNFILLED, True), ('', False)):
        net, proj, fn, calls, _ = stub([], lambda source: False)
        fn.update(best_score=2000, asm=asm)
        preflight.run(net, proj, fn, max_profiles=2)
        assert (['-O2', '-g'] in [flags for flags, _ in calls]) is first
