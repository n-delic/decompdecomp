---
title: two s16 counted loops over byte tables, one counter each and the tables declared as rows (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function looked like: a 125-instruction N64 scene-reset routine. A search loop over the players (`s16`
counter, exits with `break` after calls) and a counted loop over scene slots (two calls per slot), each reading byte
or halfword tables at a fixed stride (`0x30`, `0x2C8`, `0x8B4`). The target extends each counter with `sll 16; sra 16`
at every use and reads every table through gas's macro addressing (`lb $v0, SYM($v0)`, which the assembler expands to
`lui $at; addu $at, $at, $v0; lb $v0, %lo(SYM)($at)`): no table address is hoisted, the frame is 0x20 (`$s0..$s2`).

The source change, and the measured result (the app's judge-worker, own profile):
- The saved best was a search-mangled m2c draft (1180): `goto` loops over a word shadow `v = c << 0x10` read as
  `(v >> 0x10)`. Written plainly as `for (i = 0; i < playerCount; i++) { if (T2[T1[i][0]][0] != 1) { ...; break; } }`
  and `for (i = 0; i < gSceneSlotCount; i++) { ...(Slots[i].id); ...(T3[i][0]); }` with `s16 i` and the tables
  declared as rows (`extern u8 T1[][0x30]; extern s8 T2[][0x2C8];`, a record for the `s16` one): 485.
- One `s16` counter per loop instead of the shared `i`: 0. The shared counter lives across the second loop's calls,
  so the first loop's uses took `$s1` too; its own counter stays in `$a0` with the `li $a1, 1` hoisted beside it.
  The library's `loop_counter_block_scope` makes this step from the 485 source by itself.
- From the pristine m2c draft (3258) the library reaches 0 once two things are given: m2c's shifted shadow read as
  the counter (decomp-repair rule `m2c_shifted_counter_shadow`, #4245: 3258 -> 2008, then `explicit_loop_backedge`,
  `arm_head_widen` reach 485), and the tables typed as records with their declared element type (630, then
  `goto_backward_loop` 335 and `arm_invariant_sink` 0). `record_slot_table` offers the records but types the `s8`
  table's field `u16` (825, the chain stops at 200) and its cap of 6 children drops the third table: on the repair
  list (1797925128-3143).

Failed experiments that would otherwise be repeated:
- The same `for` loops with m2c's pointer arithmetic (`*(T + i * K)` on `extern s8 T[];`), or with a cast to a row
  pointer (`((s8 (*)[K]) T)[i][0]`), or flat subscripts (`T[i * K]`): 2288 each. Only a table *declared* with rows (or
  as records) keeps the symbol in the address; the flat forms give loop.c an `la` to hoist into `$s3`/`$s4` (frame 0x28).
  In `goto` loops the flat forms are not hoisted (no loop notes), which is why m2c's draft kept the target's addressing.
- Rewriting only the first loop as `for` + `break` on the library's 485 source: 910.

What is controlled evidence and what is one function: one function; each score above is the judge-worker's exact
score of a source kept in the session, and the final source is recorded by the app as matched.
