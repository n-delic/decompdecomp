---
title: KMC 2.7.2 float routine: a field reloaded after a skipped arm, and operands the target builds before a branch
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 98-instruction car-physics routine of an N64 racing game (gcc-2.7.2-kmc `-G0 -mips3 -mgp32 -mfp32 -O2`, the
project's profile, unchanged). It clears three fields (`0x13C`, `0x134`, `0x138`), returns if a speed field is below
the cleared one, then in one arm scales a field by `100.0f`, and in the other computes `r = 1 - speed / max` (guarded
by `max < 0.1f`), squares it twice, multiplies by `max` and a grip field and halves it under a flag. The saved best
was m2c's draft with a `do { } while (0)` around the first load: 705, every row a register, order or a missing load.

The source change, and the measured result before and after (scores, the judge used):

The app's judge (`fast_judge.py`, confirmed with `compile_and_diff`): 705 -> 200 -> 90 -> 80 (the app's own local
pass, a fence) -> 65 -> 0. In the exact source, each step undone alone scores:

- `M2C_FIELD(p, s32 *, 0x138) = 0;` written as an `f32` `= 0.0f` store: 450. cse records an SFmode store of the
  constant 0.0 as an equivalence, and later `0.0f` compares read the cleared field back (`lwc1 $f6, 0x138($a0)` used
  as zero) where the target builds it with `mtc1 $zero`. Rule `float_zero_store_word`.
- The target reloads `max` (`lwc1 $f2, 0x438($a0)`) after the guarded arm. cse follows a branch around a block that
  has no label (`-fcse-skip-blocks`) and keeps every equivalence the block does not set (cse.c
  `invalidate_skipped_block`), so the product's read became the local's register. It reloads only when the skipped
  arm sets the register that holds the field: `max = M2C_FIELD(..0x438); if (!(max < 0.1f)) { ratio = 1.0f - speed /
  max; max = ratio; }` (a dead assignment; the split `ratio = speed / max; ratio = 1.0f - ratio;` scores the same).
  Without it 170. Fences or labels in the arm (`do { } while (0)`, a `goto skip`) changed nothing. Rule
  `skipped_arm_field_local_reassign`.
- `lui $at; mtc1 $at, $ft1` before the arm's `bc1f`: the constant is a local set before the inner `if`; the literal
  in the arm: 415. A fresh local gave 55; the original held it in `grip`, the f32 local the other arm sets first (dead
  in this arm), 0. Rule `branch_literal_local_before_if` (the fresh local); choosing the dead local is on the repair
  list (1797919250-b0fe).
- `lwc1 $ft1, 0x604($a0)` before the `bc1tl` of the `max < 0.1f` test: the grip field is read into a local before that
  `if`, not in the product after it: 1165 without. Rule `branch_field_read_local_before_if`.
- The speed field loaded before the `0x13C` store (`lwc1 $ft2, 0x3C; sw $zero, 0x13C; lwc1 $fv1, 0x13C`): no fence.
  The guard and the first arm read `M2C_FIELD(..0x13C)` directly and `ratio = M2C_FIELD(..0x13C);` is assigned after
  the returning arm: 80 with `ratio` set before the guard (sched1 launches a single-set pseudo's load as soon as it
  is ready, and `ratio` was set twice while `speed` was set once). Rule `guard_field_local_sink_past_return_arm`.
- One local per value: the `0x608` read in its own local, not the sign-flip `t` (15 without; the library's
  `arm_private_rename` finds it).

Failed experiments that would otherwise be repeated:

- The `do { } while (0)` around the speed load fixes the first three rows but doubles speed's references, so global.c
  allocates it before `max` and `grip` ($f4/$f6 for $f8): every fenced variant stopped at 65 to 80.
- Holding 100.0f in `force`, `max`, `sq` or `t`: 130, 145, 180, 440; only the sibling arm's dead `grip` gives 0.
- `if`/`else` and ternary spellings of the `max < 0.1f` arm, a label in it, `>=`: 200 or worse (595 for `>=`).

What is controlled evidence and what is one function:

One function. The cse skip-block rule is read from the compiler source (cse.c `cse_end_of_basic_block`,
`invalidate_skipped_block`) and agrees with the measurements (the reload appears exactly when the arm sets the
field's register). The zero-store equivalence and the sched1 birthing boost are hypotheses that fit the scores.
