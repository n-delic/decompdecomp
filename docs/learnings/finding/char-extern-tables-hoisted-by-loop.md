---
title: Byte-addressed extern tables get their symbols hoisted out of a while loop; typed row arrays do not
kind: finding
compiler: sn-n64-272-0001 -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-07
---

What the function (or case) looked like and the exact compiler and flags:

An N64 racing game's draw-list unlink (179 instructions): walk a doubly linked list of 0x24-byte poly records from a
list's head (`while ((s16)cur != -2)`), and when the index is found unlink it (head, tail, middle or only entry), mark
the record free (0xFC), update the free hint and two counters. The compiler map put the range under SN64 GCC 2.7.2
(0001) `-G0 -mips3 -O1 -mgas -meb -mhard-float`; the project default (GCC 2.8.1 + SN as) never got close (best 385).
The target keeps every table access in place inside the loop (`lui $at, %hi(SYM); addu $at, $at, $vN;
lh %lo(SYM)($at)`) while the constants (-4, -2, 0xFC), `(s16)arg0`, `list * 8` and `&drawListEntries[list]` sit in
registers before the loop.

The source change, and the measured result before and after (scores, the judge used):

- Saved best (m2c goto loop, constants in phantom locals `dead`, `neg2`, `__repair_constant`): 385 own profile, 225
  under the 0001 profile. Its only remaining row was `move $v1, $v0` at the loop entry.
- A real `while ((s16)cur != -2)` loop gives that move: jump.c duplicates the exit test at the entry and CSE shares the
  `sll` between the entry test and the loop's `(s16)cur`. But with m2c's `extern char SYM[]` tables read as
  `*(s16 *)(SYM + i * 0x24)` the score went to 10795: loop.c hoisted every symbol (`lui $tN; addiu $tN`) out of the loop.
- The cause (loop.c dump, `passes.py --toolchain sn-n64-272-0001`): for `SYM + i * K` expand forces the symbol into a
  pseudo before computing the index; CSE then shares it across the block, so it is a long-lived invariant
  `(set (reg) (symbol_ref))` and passes `move_movables`' test `threshold * savings * lifetime >= insn_count`
  (life 8, savings 2 for one table). An `ARRAY_REF` (`SYM[i][0]` with `extern s16 SYM[][0x12]`) computes the index first,
  so the symbol's pseudo lives one insn and is "not desirable" to move.
- Declaring every table as a typed row array (`extern u8 polyRecords[][0x24]`, `extern s16 polyRows[][0x12]`,
  `extern s16 polySlotStarts[][4]`, ...) and indexing `SYM[i][0]`: 655. Computing `entry = drawListEntries[list]`
  inside the found branch (loop.c hoists it, as the target does) instead of before the loop: 220. Taking the first
  parameter as `s32 arg0` and narrowing it in a local `s16 idx = arg0` (the target copies `$a0` to `$a3` at entry): 0.
  Applied with `suggest` under the 0001 profile; the app records the function matched.

Failed experiments that would otherwise be repeated:

- Re-spelling the entry test in the goto form (`var_v1 = var_a2 << 16` before, after, or shared with `(s16)var_a2`):
  360 to 1745; only the loop rotation gives the copy.
- `s16 idx` or `u16 idx` parameters: 220 (the parameter's pseudo takes `$a0`).
- `do { } while` instead of `while`: the entry duplicate test is gone.

What is controlled evidence and what is one function:

One function. The hoisting rule is from loop.c's source and dumps (controlled: the same source with only the table
declarations changed goes 10795 -> 0). decomp-repair family `char_extern_row_arrays` emits the typed row arrays.
