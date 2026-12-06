"""The repair library's Rust port of app/target_edge_diff_repairs.py (`target_edge_diff_repairs`, decomp-repair) reads the same
witnesses and asks for the same rewrites.

The second sub-router of app/diff_gated_repairs.py's KMC GCC path to move into the library (ROADMAP.md; the first is
tests/test_target_schedule_diff_rust.py). The port takes no symbol resolver, as the saved-draft and draft-restart passes give
none, so the resolver-only `adjacent_call` witness is compared without one. Each case is a made-up measurement one detector
reads; the router corpus (tests/golden/diff_gated_router_cases.json.gz) adds the rows no detector should read. Skips without
the engine library or with one from before the port."""
import gzip
import json
from pathlib import Path

import pytest

from decompnet.app import permuter_focus, rust_permuter
from decompnet.app import target_edge_diff_repairs as edge
from decompnet.app.diff_gated_repairs import _instructions

SOURCE = ('extern float g(float);\nint f(unsigned short *p, int a, int b, float x) {\n    int i;\n    for (i = 0; i < a; i++) {\n'
          '        p[i] = (unsigned short)(p[i] * b);\n    }\n    return (int)g(x) + (int)g(x * x);\n}\n')
PACKED = [line for n, offset in enumerate((0, 4, 8))
          for line in (('r', f'lwl $t{n}, {offset}($a1)', f'lw $t{n}, {offset}($a1)'), (' ', f'lwr $t{n}, {offset + 3}($a1)', 'nop'))] + \
         [line for n, offset in enumerate((0, 4, 8))
          for line in (('r', f'swl $t{n}, {offset}($a0)', f'sw $t{n}, {offset}($a0)'), (' ', f'swr $t{n}, {offset + 3}($a0)', 'nop'))]
WITNESSES = [
    ('increment_edge', [('r', 'bnel $a0, $a1, .L1', 'bne $a0, $a1, .L1'), (' ', 'addiu $a0, $a0, 1', 'andi $v0, $a0, 255')],
     '.L0:\n    nop\n.L1:\n    slt $v1, $a2, $a0\n    bnez $v1, .L0\n'),
    ('float_call_reuse', [(' ', 'sdc1 $f20, 0($sp)', 'sdc1 $f20, 0($sp)'), (' ', 'sdc1 $f22, 8($sp)', 'sdc1 $f22, 8($sp)'),
                          (' ', 'jal g', 'jal g'), (' ', 'nop', 'nop'), (' ', 'mov.s $f20, $f0', 'mov.s $f20, $f0'),
                          ('r', 'mov.s $f22, $f2', 'mov.s $f4, $f2'), (' ', 'jal h', 'jal h'), (' ', 'nop', 'nop'),
                          (' ', 'mul.s $f4, $f20, $f22', 'mul.s $f4, $f20, $f22'), (' ', 'bc1t .L1', 'bc1t .L1')], ''),
    ('narrow_multiply', [(' ', 'lhu $a0, 0($a1)', 'lhu $a0, 0($a1)'), ('r', 'multu $a0, $a2', 'multu $a2, $a0'),
                         (' ', 'mflo $v0', 'mflo $v0')], ''),
    ('duplicate_bias', [(' ', 'cvt.d.w $f0, $f2', 'cvt.d.w $f0, $f2'), (' ', 'bltz $a0, .L1', 'bltz $a0, .L1'),
                        (' ', 'ldc1 $f4, 0($at)', 'ldc1 $f4, 0($at)'), (' ', 'add.d $f6, $f0, $f4', 'add.d $f6, $f0, $f4'),
                        ('r', 'nop', 'ldc1 $f4, 0($at)'), ('r', 'nop', 'add.d $f8, $f0, $f4')], ''),
    ('packed_copy', PACKED, ''),
    ('saved_float_zero', [(' ', 'mtc1 $zero, $f20', 'mtc1 $zero, $f20'), (' ', 'beqz $a0, .L1', 'beqz $a0, .L1'),
                          (' ', 'swc1 $f20, 0($a1)', 'swc1 $f20, 0($a1)'), (' ', 'swc1 $f20, 4($a1)', 'swc1 $f20, 4($a1)'),
                          ('r', 'swc1 $f20, 16($sp)', 'sw $zero, 16($sp)'), (' ', 'jal g', 'jal g')], ''),
    ('exchange_store_arms', [('r', 'beql $a0, $zero, .L1', 'bnel $a0, $zero, .L1'), (' ', 'andi $v0, $a1, 255', 'andi $v0, $a2, 255')],
     '.L1:\n    sw $v0, 0($a3)\n'),
    ('packed_key', [(' ', 'srl $v1, $a2, 4', 'srl $v1, $a2, 4'), (' ', 'lbu $t0, 0($a0)', 'lbu $t0, 0($a0)'), ('r', 'sll $t0, $t0, 8', 'lbu $t1, 1($a0)'),
                    ('r', 'lbu $t1, 1($a0)', 'sll $t0, $t0, 8'), (' ', 'sll $t1, $t1, 16', 'sll $t1, $t1, 16'),
                    (' ', 'or $v0, $t0, $t1', 'or $v0, $t0, $t1'), (' ', 'or $v0, $v0, $a1', 'or $v0, $v0, $a1'),
                    ], ''),
    ('interleaved_field', [(' ', 'lwc1 $f0, 0($a0)', 'lwc1 $f0, 0($a0)'), ('r', 'sh $t0, 4($a0)', 'sub.s $f2, $f0, $f4'),
                           (' ', 'sh $t1, 6($a0)', 'sh $t0, 4($a0)'), ('r', 'sub.s $f2, $f0, $f4', 'sh $t1, 6($a0)'),
                           (' ', 'swc1 $f2, 0($a0)', 'swc1 $f2, 0($a0)')], ''),
]
CORPUS = Path(__file__).parent / 'golden' / 'diff_gated_router_cases.json.gz'


@pytest.fixture(scope='module')
def library():
    if rust_permuter.library_call('target_edge_diff_repairs.evidence', '', 'f', '', [], [], [], '', True, []) is None:
        pytest.skip("the repair library's engine (with target_edge_diff_repairs) is not built")


def _python_evidence(rows, target, candidate, asm, big_endian, flags):
    found = []
    for name, signature in (
            ('increment_edge', edge._edges(rows, asm)), ('float_call_reuse', edge._float_calls(rows, target, candidate)),
            ('narrow_multiply', edge._narrow_mult(rows)), ('duplicate_bias', edge._bias(target, candidate)),
            ('packed_copy', '-fstrict-aliasing' not in flags and edge._packed(target, candidate, big_endian)),
            ('saved_float_zero', edge._zero_calls(target, candidate)), ('exchange_store_arms', edge._store_polarity(rows, asm)),
            ('packed_key', edge._key_stages(target, candidate)), ('interleaved_field', edge._float_stores(target, candidate))):
        if signature:
            found.append([name, [] if signature is True else sorted([list(item) if isinstance(item, tuple) else item
                                                                     for item in signature])])
    return found


def _rust(call, source, name, header, rows, target, candidate, asm, big_endian, flags):
    answer = rust_permuter.library_call(call, source, name, header, rows, [list(t) for t in target], [list(t) for t in candidate],
                                        asm, big_endian, flags)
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
        assert [found for found, _ in _python_evidence(rows, target, candidate, asm, True, ['-O2'])] == [name], name


def test_the_rust_port_reads_the_same_witnesses_and_makes_the_same_candidates(library, monkeypatch):
    monkeypatch.setenv('DECOMP_RUST_CORE', '0')
    differ, checked = [], 0
    for name, source, function, header, rows, asm in _inputs():
        target, candidate = _instructions(rows, 1), _instructions(rows, 2)
        for big_endian in (True, False):
            flags = ['-O2']
            python = _python_evidence(rows, target, candidate, asm, big_endian, flags)
            rust = _rust('target_edge_diff_repairs.evidence', source, function, header, rows, target, candidate, asm, big_endian, flags)
            made = [list(pair) for pair in edge.proposals(source, function, header, rows, target, candidate, asm,
                                                          big_endian=big_endian, flags=flags)]
            ported = _rust('target_edge_diff_repairs.proposals', source, function, header, rows, target, candidate, asm,
                           big_endian, flags)
            checked += 1
            if python != rust or made != ported:
                differ.append(name or source[:40])
    assert not differ, f'{len(differ)} of {checked} inputs differ, first {differ[:5]}'
    assert checked > 2000
