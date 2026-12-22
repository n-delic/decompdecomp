---
title: A record pointer stepped beside its counter is the slot set from the counter (KMC GCC 2.7.2 -O2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 43-instruction N64 actor-slot clear (KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`, the function's own profile): for
each of 4 records of 0x20 bytes in a global table, when the byte at 9 is set and (the `u8` parameter is set or the byte
at 8 is clear), free the five actor pointers at 0xC..0x1C and clear byte 9. The target keeps the record in one saved
register (`$s2`), reads `9($s2)` / `8($s2)` off it, steps it `addiu $s2, $s2, 0x20` in the loop test's delay slot, and
saves `$s0..$s4` in a 0x28 frame.

The source change, and the measured result before and after (scores, the judge used):

- Typed as `Slot D[4]` (`u8 b8; u8 active;` at 8/9, `s32 actors[5]` at 0xC) with
  `for (i = 0, s = D; i < 4; i++, s++)`: 1339 (`fast_judge.py`, the app's judge-worker). The only rows: an extra
  `addiu $s2, $s3, 9` (the flag's address as a register of its own), one more saved register (`$s5`), frame 0x30.
- The same with `for (i = 0; i < 4; i++) { s = &D[i]; ... }` (or `s = D + i;`): **0**, and the app recorded the match.
- A stepped pointer is a biv to loop.c, and the flag address read and written through it becomes a reduced giv of its
  own; set from the counter, the slot is a giv of the counter and the fields stay offsets of one register
  (hypothesis from the output, not read in loop.c).
- On m2c's untyped draft (after `pointer_byte_step_all`, 1444) the same edit gives 170, and `join_initializer_sink`
  then 0. decomp-repair rule `counter_slot_pointer` (#4287) writes it; with it the library chains the saved best
  1739 -> 465 -> 300 (`join_initializer_sink`) -> 150 (`pointer_byte_step`) -> 0 (`global_address_table`).

Failed experiments that would otherwise be repeated:

- The table indexed throughout (`D[i].active`, `D[i].actors[j]`, no pointer): 3203.
- A stepped record pointer plus a stepped inner `s32 *p` cursor: 2188.
- `-O3 -funsigned-char` (a profile 24 functions of this game use) had a closer saved attempt (200) but was never
  needed: the function's own `-O2` profile matches.

What is controlled evidence and what is one function:

One function. The rule's children were judged on this function only; it fired on no C without the shape.
