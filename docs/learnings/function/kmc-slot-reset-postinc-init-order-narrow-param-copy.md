---
title: a stored counter as a post-increment, both loop literals in the for header, and a narrow copy of a wide parameter (KMC GCC 2.7.2)
kind: function
compiler: KMC GCC 2.7.2 (gcc-2.7.2-kmc) -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 63-instruction N64 leaf that resets an 8-entry table of 7-byte records (KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`,
the project's own profile). It sets a 16-bit global from its parameter when `(u16) arg0 < 0x10`, otherwise steps and wraps
it. Then a `for` loop over an `s16 i` stores 0, a byte counter `k`, 0xB0 and a global into each record. The target has
`addu $v0, $a0, $zero; andi $a0, $a0, 0xffff` at entry with the store in the `j` slot, `move $a2, $zero` (the counter) in the
guard's `beqz` slot and `move $a1, $zero` (k) at the join, and `move $a0, $a1` before the `sb` of k, with `addiu $a1, $a1, 1`
in the loop branch's delay slot. The saved best (225) read an uninitialised local to get the entry shape.

The source change, and the measured result before and after (scores, the judge used):

From a plain rewrite (`for (i = 0; i < 8; i++)`, `k = 0;` before it, `k++;` at the end of the body), isolated
`fast_judge` and then the app:
1. `D_8014FD7C[i][0] = k++;` in place of the store and the separate step: 290 -> 145. The post-increment gives the old
   value its own pseudo (the `move $a0, $a1`). decomp-repair `store_step_postinc_fold`.
2. `for (i = 0, k = 0; i < 8; i++)` in place of `k = 0; for (i = 0; ...)`: 145 -> 120. The pseudos are numbered in
   written order. Reorg (`fill_eager_delay_slots`) moves the join's first `move $rN, $zero` into the guard's `beqz` slot
   and leaves the second at the label, so the counter is set first. Alone, from the 290 state: 270.
   decomp-repair `literal_init_into_for_header`.
3. `u16 v = arg0;` with the declarations, the arm storing `v` (parameter `s32`, test `(u16) arg0 < 0x10`): 120 -> 0. The
   narrow copy keeps a pseudo of its own, so `$a0` dies in the test's `andi` and the stored value sits in `$v0`.
   decomp-repair `narrow_parameter_copy_store`, which also reads m2c's `(u32) (arg0 & 0xFFFF) < 0x10U` spelling of the
   test (also 0 with the copy).

The rules were merged in decomp-repair #4126. Each one's child on the C before its step is that step, at the score above.

Failed experiments that would otherwise be repeated:

- Store order in the loop body (24 orders) and `k` as `s8`/`s32`/`u8`/`s16`/`u16`: identical code each time.
- `i = 0` above the `if`, with a `for`, `while` or `do`/`while`: 575 to 1120. The `for` then gets an entry test, and reorg
  steals k's `move` into both the `j` and `bnez` slots.
- For the entry: a cast in the store (`G = (u16) arg0;`), a copy inside the arm, an `s32` copy, a `u16` parameter with or
  without the copy, an `s16` or `u32` parameter, `(arg0 & 0xFFFF) < 0x10`, and an assignment inside the test
  (`(v = arg0) < 0x10`): all 120 (one, a `u16` parameter with the copy and m2c's mask test, 315). Only a narrow copy of a
  wide parameter, taken before the test, gives the entry copy (`v = arg0;` as a statement before the `if` works as well
  as the initialiser).

What is controlled evidence and what is one function:

One function, judged by the app (recorded 225 -> 145 -> 120 -> 0). The register and delay-slot explanations come from this
function's cc1 dumps (`passes.py --save`) and reading reorg.c. Store-step fold alone on the m2c draft: 750 -> 575.
