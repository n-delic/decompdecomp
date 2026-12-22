---
title: KMC GCC 2.7.2 u8 parameter copied late, && guards as nested ifs, per-arm table locals
kind: function
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 99-instruction recursive track-distance function of an N64 racing game (KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2`),
three arms on a mode byte and a slot index, each reading a `s16` table row (`[arg3][arg1]`, rows of 0x50 bytes) and
returning `v - n`, or a wrapped distance, or the recursion on the next slot. Tells in the target:
- `move $s1, $a2` then `move $t0, $a0`, and `andi $v0, $t0, 0xff` at the test plus `andi $a0, $t0, 0xff` again at the
  recursive call: a `u8` parameter, not `s32 arg0` with `arg0 & 0xFF`.
- `bltz v; slt; beqz` with `v - n` in the delay slot: two branches, not one `&&` value.
- each arm computes its row product (`sll; addu; sll 4`) before the table base (`lui; addiu`), the row in `$v0`.

The source change, and the measured result before and after (scores, the judge used):

App judge (`fast_judge`, confirmed with `setup.py try`), from the m2c draft at 3993:
1. Typed tables and early returns per arm (record types from the matched neighbours): 3660, then `if (x >= arg3) { d -= ...; }
   return d;` for the `bnel` tails: 3260.
2. `if (v >= 0 && v >= n) { return v - n; }` as `if (v >= 0) { if (v >= n) { return v - n; } }`: 2590. GCC 2.7.2 folds
   `&&`/`||` of two simple comparisons (locals and constants) into a branchless `slt`/`srl`/`and` value (fold_truthop with
   BRANCH_COST 2); memory operands or nested ifs keep the branches. On the exact source the `&&` spelling scores 1160.
   decomp-repair rule `and_compare_return_nested` (#4473).
3. The row product in a local first (`row = arg3 * 80; q = ...; v = *(s16 *)((u8 *)q + row);`): 1230.
4. m2c's `v`/`d` shared by the three arms split into one local per arm: 295.
5. Arm 3's `row`/`q` its own locals and the table pointer its own statement with the index added at the use
   (`q = t->start[0]; v = *(s16 *)((u8 *)(q + arg1) + row);`): 210 (each alone worse: 515, 895). sched1's
   `adjust_priority` gives an insn that births a single-set pseudo top priority (scheduled late): with both chains
   single-set the tie goes by insn order (`rank_for_schedule`), the row first; a row shared by two arms keeps the order but
   becomes global and loses `$v0`. Repair list 1797957664-3780.
6. `row` reused for the second product (`row = seg * 80; d -= *(s16 *)((u8 *)(q + arg1) + row);`): 205.
7. `u8 arg0` (the test `arg0 == 0`, the call passing `arg0`): 0. assign_parms emits a narrow parameter's conversion after
   every other parameter copy, so its `move` comes after the others in sched2's tie-break, and each QImode use is
   zero-extended again (`andi`) in blocks CSE doesn't share. decomp-repair `mask_parameter_narrow` already makes this step.

Failed experiments that would otherwise be repeated:

- One `ret` local and a single `return` (every combination of the three arms): 3410-3895.
- Real 2D indexing (`t->start[arg3][arg1]`, `D_8016A168[arg3][arg1]`): 2145-2985.
- `row` set twice in one arm (`row = arg3; row *= 80;`): 1640; the row as an operand inline: 1645.
- `q = BASE; q += arg1;`: 1910. `&t->start[0][arg1]`, `arg1 + t->start[0]`, byte sums: all 515 (invariant).
- Row shared between other arm pairs (arms 2 and 3, all three): 305-1640.

What is controlled evidence and what is one function:

One function. The fold_truthop, assign_parms and adjust_priority readings come from the compiler's dumps (`passes.py
--sched-verbose`, the `.greg` conflicts) and the gcc-2.7.2-kmc source tree (`sched.c` `rank_for_schedule`); the
`&&` rule was checked on this function's before/after sources only.
