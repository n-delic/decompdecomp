---
title: A scaled round-up sum written as accumulation, and a discarded volatile read in a call's delay slot (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: controlled
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags: a 270-instruction N64 load-slot allocator
(KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2`). It adds up five rounded-up sizes from a size table (`(x + 15) >> 4`
each, one `sll 4` at the end) plus a few more in each arm of an `if`, checks the total against the pool's free bytes,
then fills four 12-byte load-slot records, each after a `findFreeLoadSlot()` call. Three things differed from the
draft:
- the first block's `addu`s all had the new term first and the total second (`addu $v0, $v0(term), $v1(total)`);
- a CSE-made table address (`lui/addiu $a2, &table[0x3E]`, read only in the `else` arm as `-0xAC($a0)`) sat at the
  start of the block where ours had it just before the branch;
- a dead `lui $v0, %hi(bank); jal findFreeLoadSlot; lbu $v0, %lo(bank)($v0)` stood before the first call only.

The source change, and the measured result before and after (scores, the judge used): app's judge (fast_judge and
`compile_and_diff`), scoring version 2.
- A typed rewrite of m2c's draft: a `{ u8 rom; u8 bank; s8 active; u8 pad; s32 addr; s32 size; }` record array, the
  sizes as one `s32` table indexed by asset id (`T[c + 0x3E]`, `T[(page % 3) + 19]`), and each block as
  `G = findFreeLoadSlot(); slot = &slots[G];` (the call result written straight to its global) took it from 2940 to 1385.
- The extern declared `volatile`, with a bare `bank;` statement before the first call: 1385 -> 1085. The read is the
  game's. reorg moved it into the `jal`'s slot, where it is dead. A plain read is deleted as dead. The cast form
  `(void)*(volatile u8 *)&bank;` builds the address first (250 instead of 0).
- The sum written one term per statement, `size = ALIGN16(T[c + 0x3E]); size += ALIGN16(T[c + 0x4E]); ...` with
  `#define ALIGN16(x) ((((u32) ((x) + 0xF)) >> 4) * 16)`: 1085 -> 0. The `else` arm's three terms as three `+=` likewise.
  As one expression `(a' + b' + ...) * 16`, every add has the total first, and fold factors the scale either way, so
  the target's single `sll` is no evidence of a single expression. The table address is then made at the last term
  (combine re-emits the CSE'd set at its last three-insn combination). Being set once and live at the block's end, it
  gets sched.c's `LAUNCH_PRIORITY` (`birthing_insn_p`) and goes last.

Failed experiments that would otherwise be repeated: all 16 operand orders of the one-expression sum's tree (best 1385,
the left-associated one); index spellings of the table reads (`T[K + c]`, `(T + c)[K]`, `(T + K)[c]`, a `c` local, the
side scalars as `T[9]`, `T[10]`, `T[12]`), all identical code; separate extern symbols per sub-table (frame 0x40
instead of 0x58: the CSE-related form's combine-made `(use (reg))` insns are what give the frame its extra words);
a table pointer local assigned once or twice (1090 and worse); a `static inline` size helper (3300-4500); per-term
locals summed right-nested (1915).

What is controlled evidence and what is one function: one function. decomp-repair rules
`scaled_round_up_sum_accumulate` (#4372, extended in #4380 for `v = v + t1 + t2 ...`) and
`call_slot_volatile_extern_read` (#4372), with the library's `merge_disjoint_temporaries`, take the untouched m2c draft
from 2940 through 1485 and 1330 to 0. The sum split alone on the draft: 2940 -> 1500 in reverse of m2c's term order
(m2c reads each `addu new, total` as `new + total` and so lists the last-written term first), 2320 in m2c's order.
The scheduler and combine explanations come from reading the reconstructed 2.7.2 source and the `-da` dumps.
They are hypotheses; the judge decided each result.
