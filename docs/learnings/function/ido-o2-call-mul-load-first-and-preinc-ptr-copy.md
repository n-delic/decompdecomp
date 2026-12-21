---
title: "IDO 7.1 -O2: call-bearing float multiply operand order and pre-increment loop pointer copy"
kind: function
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
arch: mips
console: n64
score_before: 300
score_after: 0
repair_family: call_mul_commute_ptr_copy
evidence: verified
date: 2026-12-21
---

# IDO 7.1 `-O2`: call-bearing float multiply operand order and pre-increment loop pointer copy

## Symptom

A 135-instruction N64 IDO 7.1 `-O2` function (`func_80289BDC` in `aero-fighters-assaul`) stalled at score 300 with two independent mismatches:

1. **Five swapped float temporary pairs across `sub.s`/`add.s` and `lwc1`:**
   The target computed `sub.s $f6, $f0, $f20; lwc1 $f8, 0x188c($s2); mul.s $f10, $f6, $f8` (and the same `$f18/$f4`, `$f10/$f16`, `$f8/$f10` pairs in all five stores), while the saved best swapped the two float registers in every pair (`sub.s $f8; lwc1 $f6`).
2. **Missing `move $s0, $s6` before the third call in loop 1:**
   Loop 1 ended with `addiu $s6, $s6, 0xc; ... bnez $at, ...; swc1 $f4, -0xc($s6)` instead of `move $s0, $s6` before `jal func_8023499C` and `swc1 $f4, ($s0)` in the branch delay slot.

## Source change

1. Commuted the float multiplication operands so the memory load precedes the call expression on all five stores:
   ```c
   /* before */
   *(f32 *)s4 = (func_8023499C() - 0.5f) * *(f32 *)(arg0 + 0x188C) * 0.5f;
   /* after */
   *(f32 *)s4 = *(f32 *)(arg0 + 0x188C) * (func_8023499C() - 0.5f) * 0.5f;
   ```
2. Staged a pre-increment pointer copy before the final call-fed store in loop 1 (matching loop 2):
   ```c
   dst = s6;
   *(f32 *)dst = *(f32 *)(arg0 + 0x188C) * (func_8023499C() + 0.5f) * 0.5f;
   ```

## Measurements (single function, controlled ablation)

| Candidate | Score | Notes |
| --- | ---: | --- |
| Saved best | 300 | 10 float regalloc, 1 missing `move $s0, $s6`, 1 `bnez` offset, 1 `-0xc($s6)` |
| 5 call-mul load-first swaps alone | 250 | Fixes all 10 float regalloc rows |
| Loop 1 `dst = s6;` copy alone | 50 | Fixes `move $s0, $s6`, `bnez` offset, and `swc1 $f4, ($s0)` |
| Both combined | 0 | Byte-identical (135 insns) |

## Why existing families missed it

- `commuted_factor` requires `pure(left) && pure(right)`, so it skips any multiplication with a function call on one side.
- `float_mul_operand_swap` only matches simple atoms (`IDENT`, float literals, `M2C_FIELD(...)`).
- No existing family staged a pre-increment pointer copy (`dst = ptr; *(T *)dst = call_expr;`) before a loop-latch pointer increment.

Implemented in Rust-only `decomp-repair` family `call_mul_commute_ptr_copy` (RetroReversing/decomp-repair#3741; child #0 on the saved best scores 0).
