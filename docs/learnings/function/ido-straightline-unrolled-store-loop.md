---
title: ido straightline unrolled store loop
kind: function
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared
evidence: observation
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

- Project: `aero-fighters-assaul`, function `func_8030347C` (12 instructions, 48 bytes).
- Compiler and flags: `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`.
- Target assembly clears `0x48($a0)` (`sb $zero, 0x48($a0)`), stores `0xFF` to `0($a0)` and `4($a0)`, then computes `addiu $v0, $zero, 2; sll $t6, $v0, 2; addu $v1, $a0, $t6` and stores `0xFF` to `0($v1)`, `4($v1)`, `8($v1)`, `0xC($v1)` with no loop branch.
- This is IDO `-O2` 4x loop unrolling of a 6-iteration scalar store loop: 2 peeled remainder stores (`6 % 4 = 2`) followed by a single 4-store unrolled body with the branch eliminated.

The source change, and the measured result before and after (scores, the judge used):

- Starting from the saved m2c draft (score 355 in app judge / 915 under current scorer): 2 `M2C_FIELD(arg0, s32 *, ...)` stores, `temp_v1 = (s8 *) arg0 + (2 * 4);`, and 4 `M2C_FIELD(temp_v1, s32 *, ...)` stores.
- Re-rolling the 6 stores into `for (i = 0; i < 6; i++) { *(s32 *)((u8 *)arg0 + i * 4) = 0xFF; }`: **score 40** (`fast_judge.py`), with all 12 instructions and registers identical except the 4 unrolled body stores scheduled as `4($v1), 8($v1), 0xc($v1), 0($v1)`.
- Writing the same 6-iteration loop as `i = 0; do { *(s32 *)((u8 *)arg0 + i * 4) = 0xFF; i++; } while (i < 6);`: **score 0** (byte-identical, confirmed in app judge).
- Automated in `RetroReversing/decomp-repair#3745` (`ido_unrolled_store_loop`): starting from the saved `best.c`, `child_0` (`do-while`) scores **0** and `child_1` (`for`) scores **40**.

Failed experiments that would otherwise be repeated:

- Flat constant-offset stores or `s32 i = 2; p = arg0 + (i << 2);`: IDO constant-folds `2` into `addiu $v0, $a0, 8` (435-915) instead of emitting `addiu $v0, $zero, 2; sll $t6, $v0, 2; addu $v1, $a0, $t6`.
- `u8 i` loop counter: prevents 4x unrolling and emits a rolled loop with `andi $v0, $v0, 0xff` (1570).
- `u32 i` or `while (i < 6)` with `i++` inside the subscript or `s32 *arg0`: all normalize to the same `for`-loop schedule (40).
- Moving `*(u8 *)(arg0 + 0x48) = 0;` after the loop: schedules `sb` into the `jr $ra` delay slot (290).

What is controlled evidence and what is one function:

- Single-function observation on `aero-fighters-assaul/func_8030347C` under `ido-7.1 -O2`.
