---
title: IDO 7.1 branch-local float temp inline, ascending store order, and unsigned byte store
kind: function
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: observation
date: 2026-12-18
---

## Function and compiler

`aero-fighters-assaul` `func_802E988C` (103 instructions), compiled with
`ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`.
Saved best was stuck at score 270 (30 float/int register differences, 4 reordered instructions)
across three `if (arg3 == 1/2/5)` color-setup branches followed by a vtable call, `copy_matrix`,
and a trailing byte store `*(s8 *)(arg0 + 0xB0) = 1`.

## Source change and measured results

1. Inlined branch-local `f32` temporaries (`sv`, `temp`) back into their `(s16)` pointer-offset
   stores across all three arms, removed the unused `f32` declarations, and restored ascending
   offset order (`0x7A`, `0x7C`, `0x7E`, `0x8E`, `0x90`) in every arm.
   - Hypothesis (unconfirmed in compiler source): assigning a float product to a user `f32` local
     allocates it to `$fv1` (`$f2`) rather than a round-robin temporary `$ft0..$ft5`, shifting the
     cyclic `$ftN` allocator by one slot for all subsequent arms. Meanwhile IDO's scheduler already
     hoists non-aliasing trailing constant stores (`0x8E = 1`, `0x90 = 0.5f`) ahead of
     `trunc.w.s`/`sh` when written in natural ascending offset order.
   - Effect: eliminated all 30 float register mismatches and all 4 reordered instructions in one
     step.
2. Changed the trailing `*(s8 *)(arg0 + 0xB0) = 1;` to `*(u8 *)(arg0 + 0xB0) = 1;`.
   - Hypothesis (unconfirmed in compiler source): after calls clobber `$v1` (which held signed
     constant `1` earlier), IDO reloads `1` into `$v1` for `*(s8 *)`, whereas `*(u8 *)` allocates
     the next round-robin temporary (`$t2`).
   - Combined result (app judge `compile_and_diff` and `fast_judge.py`): **270 -> 0**
     (byte-identical, rev `f6ca296bc4b88bd58fe1`).
   - Automated as Rust-only `decomp-repair` family `ido_branch_float_temp_inline`
     (`RetroReversing/decomp-repair#3648`): `decomprepair propose best.c --function func_802E988C
     --only ido_branch_float_temp_inline` child 0 scores **270 -> 0** in one step.

## Failed experiments that would otherwise be repeated

- Inlining `sv` in branch 1 alone scored 880 (worse than 270) because shifting branch 1's `$ftN`
  phase without normalizing branches 2 and 3 desynchronized the later arms.
- Changing the vtable call's `0.0f` (`f32`) second argument to `0` (`s32`) regressed `addiu $a1,
  $zero, 0` to `move $a1, $zero` (score 210); IDO emits `addiu $a1, $zero, 0` for `0.0f` passed
  in `$a1` (when argument 1 is an integer pointer).

## Scope of evidence

Single-function observation on `aero-fighters-assaul` `func_802E988C`, reproduced end-to-end by
`ido_branch_float_temp_inline` (`RetroReversing/decomp-repair#3648`).
