"""The repair library's Rust port of app/target_guard_width_diff_repairs.py (`target_guard_width_diff_repairs`, decomp-repair)
reads the same witnesses and asks for the same rewrites.

The third sub-router of app/diff_gated_repairs.py's KMC GCC path to move into the library (ROADMAP.md; before it
tests/test_target_schedule_diff_rust.py and tests/test_target_edge_diff_rust.py). The port takes no symbol resolver, as the
saved-draft and draft-restart passes give none, so the resolver-only `mask_literal` witness is compared without one. Each case is
a made-up measurement one detector reads; the router corpus (tests/golden/diff_gated_router_cases.json.gz) adds the rows no
detector should read. Skips without the engine library or with one from before the port."""
import gzip
import json
from pathlib import Path

import pytest

from decompnet.app import permuter_focus, rust_permuter
from decompnet.app import target_guard_width_diff_repairs as guard
from decompnet.app.diff_gated_repairs import _instructions

SOURCE = ('extern int g(void);\nint f(unsigned char *p, int a, int b) {\n    int i;\n    if (!g()) {\n        return 0;\n    }\n'
          '    for (i = 0; i < a; i++) {\n        p[i] = (unsigned char)((a & 1) | (b & 2));\n    }\n    return a;\n}\n')
WITNESSES = [
    ('nonnull_pointer', [('r', 'lw $a0, 4($a1)', 'lw $s0, 4($a1)'), ('r', 'beqz $a0, .L1', 'beqz $s0, .L1'),
                         ('r', 'move $s0, $a0', 'nop'), (' ', 'lw $t0, 0($s0)', 'lw $t0, 0($s0)'),
                         (' ', 'lw $t1, 4($s0)', 'lw $t1, 4($s0)'), (' ', 'nop', 'nop')], ''),
    ('fallthrough_float', [('r', 'lwc1 $f0, 0($a0)', 'nop')],
     '    lwc1 $f0, 0($a0)\n    bc1t .L1\n    nop\n    lwc1 $f0, 0($a0)\n.L1:\n    c.lt.s $f0, $f2\n'),
    ('normalized_mask_or', [(' ', 'andi $t0, $a0, 1', 'andi $t0, $a0, 1'), ('r', 'sltu $t0, $zero, $t0', ''),
                            (' ', 'andi $t1, $a1, 2', 'andi $t1, $a1, 2'), ('r', 'sltu $t1, $zero, $t1', ''),
                            (' ', 'or $v0, $t0, $t1', 'or $v0, $t0, $t1'), (' ', 'beqz $v0, .L1', 'beqz $v0, .L1')], ''),
    ('unbiased_cursor', [(' ', 'nop', 'addiu $a1, $a2, 4'), ('r', 'sb $t0, 0($a1)', 'sb $t0, -4($a1)'),
                         ('r', 'sb $t1, 1($a1)', 'sb $t1, -3($a1)'), (' ', 'addiu $a1, $a1, 2', 'addiu $a1, $a1, 2')],
     '.L1:\n    nop\n    bnez $a0, .L1\n'),
    ('embedded_flag', [('r', 'andi $v0, $a0, 1', 'andi $s0, $a0, 1'), (' ', 'move $s0, $v0', 'move $s0, $v0'),
                       (' ', 'andi $v1, $v0, 255', 'andi $v1, $v0, 255'), (' ', 'bnez $v1, .L1', 'bnez $v1, .L1')], ''),
    ('null_immediate', [(' ', 'jal g', 'jal g'), (' ', 'nop', 'nop'), ('r', 'beqz $v0, .L1', 'beqz $v0, .L1'),
                        ('r', 'addiu $a0, $zero, 5', 'addiu $a0, $zero, 6'), (' ', 'sh $t0, 0($s0)', 'sh $t0, 0($s0)'),
                        (' ', 'sb $a0, 2($s0)', 'sb $a0, 2($s0)'), (' ', 'sb $a0, 3($s0)', 'sb $a0, 3($s0)'),
                        (' ', 'nop', 'nop'), (' ', 'nop', 'nop')], ''),
    ('split_seed', [(' ', 'addiu $a1, $zero, 10', 'addiu $a1, $zero, 10'), (' ', 'sltu $v0, $a1, $a2', 'sltu $v0, $a1, $a2'),
                    (' ', 'bnez $v0, .L1', 'bnez $v0, .L1'), ('r', 'addiu $a3, $zero, 10', ''),
                    (' ', 'addiu $a3, $a3, 1', 'addiu $a3, $a3, 1')], ''),
    ('ordinary_halfword', [(' ', 'lhu $a0, 16($sp)', 'lhu $a0, 16($sp)'), ('r', 'addu $v0, $a0, $a1', 'andi $a0, $a0, 65535')], ''),
    ('signed_adjust', [(' ', 'bltz $a0, .L1', 'bltz $a0, .L1'), ('r', 'addiu $a0, $a0, -1', 'addiu $v0, $a0, -1'),
                       (' ', 'subu $a0, $zero, $a0', 'subu $v0, $zero, $v0'), (' ', 'sb $a0, 0($a1)', 'sb $v0, 0($a1)')], ''),
]
CORPUS = Path(__file__).parent / 'golden' / 'diff_gated_router_cases.json.gz'


@pytest.fixture(scope='module')
def library():
    if rust_permuter.library_call('target_guard_width_diff_repairs.evidence', '', 'f', '', [], [], [], '') is None:
        pytest.skip("the repair library's engine (with target_guard_width_diff_repairs) is not built")


def _python_evidence(rows, target, candidate, asm):
    found = []
    for name, signature in (
            ('nonnull_pointer', guard._nonnull(target, candidate)), ('fallthrough_float', guard._fallthrough(rows, asm)),
            ('normalized_mask_or', guard._mask_or(target, candidate)), ('unbiased_cursor', guard._unbiased(target, candidate, asm)),
            ('embedded_flag', guard._byte_flag(rows)), ('null_immediate', guard._guard_immediate(target, candidate)),
            ('split_seed', guard._entry_seed(target, candidate)), ('ordinary_halfword', guard._ordinary_word(rows)),
            ('signed_adjust', guard._signed_adjust(rows))):
        if signature:
            found.append([name, [] if signature is True else sorted([list(item) if isinstance(item, tuple) else item
                                                                     for item in signature])])
    return found


def _rust(call, source, name, header, rows, target, candidate, asm):
    answer = rust_permuter.library_call(call, source, name, header, rows, [list(t) for t in target], [list(t) for t in candidate], asm)
    return None if answer is None else [list(item['t'] if isinstance(item, dict) else item) for item in answer]


def _inputs():
    for name, rows, asm in WITNESSES:
        yield name, SOURCE, 'f', '', list(rows), asm
    for case in json.loads(gzip.decompress(CORPUS.read_bytes())):
        rows = [tuple(row) for row in permuter_focus.normalized([tuple(row) for row in case['rows']]) if len(row) == 3]
        for variant in (rows, [(m, b, a) for m, a, b in rows]):
            if any(marker != ' ' for marker, _, _ in variant):
                yield None, case['source'], case['name'], case['header'], variant, case['asm'] or ''


def test_each_witness_reads_as_its_detector_in_python():
    for name, rows, asm in WITNESSES:
        target, candidate = _instructions(rows, 1), _instructions(rows, 2)
        assert [found for found, _ in _python_evidence(rows, target, candidate, asm)] == [name], name


def test_the_rust_port_reads_the_same_witnesses_and_makes_the_same_candidates(library, monkeypatch):
    monkeypatch.setenv('DECOMP_RUST_CORE', '0')
    differ, checked = [], 0
    for name, source, function, header, rows, asm in _inputs():
        target, candidate = _instructions(rows, 1), _instructions(rows, 2)
        python = _python_evidence(rows, target, candidate, asm)
        rust = _rust('target_guard_width_diff_repairs.evidence', source, function, header, rows, target, candidate, asm)
        made = [list(pair) for pair in guard.proposals(source, function, header, rows, target, candidate, asm)]
        ported = _rust('target_guard_width_diff_repairs.proposals', source, function, header, rows, target, candidate, asm)
        checked += 1
        if python != rust or made != ported:
            differ.append(name or source[:40])
    assert not differ, f'{len(differ)} of {checked} inputs differ, first {differ[:5]}'
    assert checked > 1000
