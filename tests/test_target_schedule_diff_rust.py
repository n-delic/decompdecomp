"""The repair library's Rust port of app/target_schedule_diff_repairs.py (`target_schedule_diff_repairs`, decomp-repair) reads the
same witnesses and asks for the same rewrites.

It is the first of the sub-routers app/diff_gated_repairs.py runs for KMC GCC after the measured prefix to move into the library
(ROADMAP.md: the saved-draft and draft-restart passes for KMC GCC run in the Rust search once the whole path is there). Each case
is a made-up measurement one detector reads; the router corpus (tests/golden/diff_gated_router_cases.json.gz) adds the rows no
detector should read. Skips without the engine library or with one from before the port."""
import gzip
import json
from pathlib import Path

import pytest

from decompnet.app import permuter_focus, rust_permuter
from decompnet.app import target_schedule_diff_repairs as schedule
from decompnet.app.diff_gated_repairs import _instructions

SOURCE = 'extern unsigned char sel;\nextern int rec[4];\nint f(int *p, int a, int b, float x, float y) {\n    int i;\n    if (a < b) {\n        return 0;\n    }\n    i = a + b;\n    p[i - 1] = rec[a];\n    *(float *)&p[1] = x * y;\n    return sel | p[2];\n}\n'
WITNESSES = [
    ('offset_shift', [(' ', 'addu $v0, $a0, $a1', 'addu $v0, $a0, $a1'), (' ', 'sll $v1, $v0, 2', 'sll $v1, $v0, 2'), ('r', 'lw $t0, 0($a2)', 'lw $t0, 0($a3)'), (' ', 'addiu $t1, $v1, -4', 'addiu $t1, $v1, -4'), (' ', 'addu $t2, $t1, $t0', 'addu $t2, $t1, $t0'), (' ', 'nop', 'nop')]),
    ('clamp_fallback', [(' ', 'bc1f .L1', 'bc1f .L1'), (' ', 'mfc1 $a0, $f0', 'mfc1 $a0, $f0'), ('r', 'addiu $a0, $zero, 1', 'addiu $a1, $zero, 1'), ('r', 'sw $a0, 0($s0)', 'sw $a1, 0($s0)')]),
    ('shared_zero', [(' ', 'slt $v0, $a0, $a1', 'slt $v0, $a0, $a1'), ('r', 'beql $v0, $zero, .L1', 'beq $v0, $zero, .L1'), (' ', 'addiu $v0, $zero, 0', 'addiu $v0, $zero, 0'), (' ', 'bnez $a2, .L2', 'bnez $a2, .L2')]),
    ('selector', [('r', 'lbu $v0, %lo(sel)($at)', 'lhu $v1, 4($a0)'), ('r', 'lhu $v1, 4($a0)', 'lbu $v0, %lo(sel)($at)'), (' ', 'or $v0, $v0, $v1', 'or $v0, $v0, $v1'), (' ', 'bnez $v0, .L1', 'bnez $v0, .L1')]),
    ('float_store_boundary', [('r', 'nop', 'swc1 $f2, 0($a0)'), ('r', 'swc1 $f0, 0($a0)', 'nop'), (' ', 'swc1 $f4, 4($a0)', 'swc1 $f4, 4($a0)')]),
    ('signed_mask', [(' ', 'andi $a0, $a0, 65535', 'andi $a0, $a0, 65535'), ('r', 'slt $v0, $a0, $a1', 'sltu $v0, $a0, $a1'), (' ', 'beqz $v0, .L1', 'beqz $v0, .L1')]),
    ('previous_record', [('r', 'addiu $a1, $a0, -1', 'sll $v0, $a0, 3'), ('r', 'sll $v0, $a1, 3', 'addiu $v1, $v0, -8'), (' ', 'addu $t0, $v0, $a2', 'addu $t0, $v0, $a2')]),
    ('numerator', [(' ', 'blez $a0, .L1', 'blez $a0, .L1'), ('r', 'lui $at, 0x3f80', 'lui $at, 0x3f80'), ('r', 'mtc1 $at, $f0', 'lw $t0, 0($a1)'), ('r', 'lw $t0, 0($a1)', 'mtc1 $at, $f0'), (' ', 'div.s $f2, $f0, $f4', 'div.s $f2, $f0, $f4')]),
    ('float_word', [(' ', 'mul.s $f0, $f2, $f4', 'mul.s $f6, $f2, $f4'), (' ', 'mfc1 $a0, $f0', 'nop'), ('r', 'sw $a0, 4($s0)', 'swc1 $f6, 4($s0)')]),
    ('volatile_record', [('r', 'lw $v0, %lo(rec)($at)', 'lw $v0, %lo(rec)($at)'), (' ', 'addu $v1, $a0, $v0', 'addu $v1, $v0, $a0'), ('r', 'sll $a0, $a0, 2', 'sll $a0, $a0, 3')]),
]
CORPUS = Path(__file__).parent / 'golden' / 'diff_gated_router_cases.json.gz'


@pytest.fixture(scope='module')
def library():
    if rust_permuter.library_call('target_schedule_diff_repairs.evidence', '', 'f', '', [], [], [], []) is None:
        pytest.skip("the repair library's engine (with target_schedule_diff_repairs) is not built")


def _python_evidence(rows, target, candidate, flags):
    found = []
    for name, signature in (
            ('offset_shift', schedule._offset_initializer(rows)), ('clamp_fallback', schedule._clamp_fallback(rows)),
            ('shared_zero', schedule._shared_zero(rows)), ('selector', schedule._selector_byte(target, candidate)),
            ('float_store_boundary', schedule._float_boundary(target, candidate)), ('signed_mask', schedule._signed_mask(rows)),
            ('previous_record', schedule._previous_strides(target, candidate)),
            ('numerator', schedule._guarded_numerator(target, candidate)),
            ('float_word', '-fstrict-aliasing' not in flags and schedule._float_word(rows)),
            ('volatile_record', schedule._volatile_record(rows, target, candidate))):
        if signature:
            found.append([name, [] if signature is True or name == 'previous_record' else sorted(signature)])
    return found


def _rust(call, source, name, header, rows, target, candidate, flags):
    answer = rust_permuter.library_call(call, source, name, header, rows, [list(t) for t in target], [list(t) for t in candidate], flags)
    return None if answer is None else [list(item['t'] if isinstance(item, dict) else item) for item in answer]


def _inputs():
    for name, rows in WITNESSES:
        yield name, SOURCE, 'f', '', list(rows)
    for case in json.loads(gzip.decompress(CORPUS.read_bytes())):
        rows = [tuple(row) for row in permuter_focus.normalized([tuple(row) for row in case['rows']]) if len(row) == 3]
        for variant in (rows, [(m, b, a) for m, a, b in rows]):
            if any(marker != ' ' for marker, _, _ in variant):
                yield None, case['source'], case['name'], case['header'], variant


def test_each_witness_reads_as_its_detector_in_python():
    for name, rows in WITNESSES:
        target, candidate = _instructions(rows, 1), _instructions(rows, 2)
        assert [found for found, _ in _python_evidence(rows, target, candidate, ['-O2'])] == [name]


def test_the_rust_port_reads_the_same_witnesses_and_makes_the_same_candidates(library, monkeypatch):
    monkeypatch.setenv('DECOMP_RUST_CORE', '0')
    differ, checked = [], 0
    for name, source, function, header, rows in _inputs():
        target, candidate = _instructions(rows, 1), _instructions(rows, 2)
        flags = ['-O2']
        python = _python_evidence(rows, target, candidate, flags)
        rust = _rust('target_schedule_diff_repairs.evidence', source, function, header, rows, target, candidate, flags)
        made = [list(pair) for pair in schedule.proposals(source, function, header, rows, target, candidate, flags)]
        ported = _rust('target_schedule_diff_repairs.proposals', source, function, header, rows, target, candidate, flags)
        checked += 1
        if python != rust or made != ported:
            differ.append(name or source[:40])
    assert not differ, f'{len(differ)} of {checked} inputs differ, first {differ[:5]}'
    assert checked > 1000
