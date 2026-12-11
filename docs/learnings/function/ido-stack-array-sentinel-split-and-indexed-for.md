---
title: IDO 7.1 stack array sentinel split and guarded pointer loop to indexed for
kind: function
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: observation
date: 2026-12-11
---

## Function and compiler

`func_802F40CC` in `aero-fighters-assaul` (N64, 320 instructions), compiled with
`ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`.

The saved best (score 12) matched all 320 instructions except 4 rows at the tail:
1. Second loop (stack spill offset): target spilled the walking pointer `$v0` across `jal func_8023413C` to `0x30($sp)`, while the saved best spilled `var_v0_2` to its user-local frame home slot `0x3c($sp)`.
2. First loop (register allocation): target compared the walking pointer `$s0` against `addiu $t6, $sp, 0x60; bne $s0, $t6`, while the saved best emitted `$t7` for `var_s0 != (sp54 + 3)`.

## Source change and measured results

Measured with the app's judge (`fast_judge.py` and `compile_and_diff`):

1. **Guarded pointer+counter `do-while` -> indexed `for` (`12 -> 10`)**:
   Replaced:
   ```c
   held = 0;
   if (((s32) arg1) > 0) {
       var_v0_2 = sp44;
       do {
           func_8023413C(*var_v0_2);
           held += 1;
           var_v0_2 += 1;
       } while (held != arg1);
   }
   ```
   with:
   ```c
   for (held = 0; held < arg1; held++) {
       func_8023413C(sp44[held]);
   }
   ```
   keeping the unused `s32 *var_v0_2;` declaration so earlier stack slots did not shift. Hypothesis (IDO 7.1 has no public source): IDO spills a user-declared pointer local to its reserved home slot (`0x3c($sp)`), whereas strength-reducing an indexed `for` loop spills the compiler-generated induction pointer to the compiler temp slot (`0x30($sp)`).

2. **Split `s32 sp54[6]` into two adjacent arrays (`10 -> 0`)**:
   Replaced `s32 sp54[6];` and `var_s0 != (sp54 + 3)` with:
   ```c
   s32 sp60[3];
   s32 sp54[3];
   ```
   (highest-offset first for IDO's top-down stack layout), rewriting `sp54[3..5]` to `sp60[0..2]` and comparing `var_s0 != sp60`. Hypothesis: evaluating `sp54 + 3` consumes an extra round-robin temporary register (`$t6` then `$t7`), whereas naming the adjacent stack array `sp60` directly emits `addiu $t6, $sp, 0x60`.

Both steps were turned into Rust-only `decomp-repair` families (`guarded_ptr_do_to_indexed_for` and `stack_array_sentinel_split`, RetroReversing/decomp-repair#2939) and verified to chain `12 -> 10 -> 0` (1 child each) from the saved best.

## Failed experiments

- Rewriting the first loop as `for (held = 0; held < 3; held++)` on `sp54[held]` / `sp54[held + 3]` (score 356: IDO unrolls/changes the constant-count indexed loop).
- Dropping `s32 *var_v0_2;` alongside the indexed `for` loop (score 14: shifts frame layout).
- Changing `var_s0 != (sp54 + 3)` to `<` (`p2_inside_lt`, `p3_outside_lt`, `p4_for_ptr_lt`: score 300) or moving `var_s0 = sp54;` inside `if` with `!=` (`p1_inside_ne`, `p5_for_ptr_ne`: still 10).

## Controlled evidence vs one function

- Controlled on `func_802F40CC`: each of the two edits was isolated via `fast_judge.py` and reproduced independently by the two Rust-only `decomp-repair` modules (`12 -> 10` and `10 -> 0`).
- One function observed so far; both IDO behaviors are labeled as hypotheses since IDO 7.1 source is not available.
