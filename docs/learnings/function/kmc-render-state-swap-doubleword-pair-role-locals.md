---
title: A render-state swap whose record must be read as members, whose $t8/$t9 values are two reused locals, and whose adjacent word pair is one s64 (KMC GCC 2.7.2)
kind: function
compiler: KMC GCC 2.7.2 (gcc-2.7.2-kmc) -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function looked like: a 97-instruction N64 render-state swap, one basic block. It exchanges about fifteen
scalar globals (mode flags, the viewport's four bounds, a `u16` depth, a display-list pointer, a byte) with the words of
a record passed in `$a0`. The target loads most values early, keeps them in `$v0`..`$t7`, saves `$s0`/`$s1` for the
byte's address and value (an 8-byte frame), and uses `$t8` for seven values in turn (four viewport bounds copied to the
record, then three more swaps) and `$t9` for two. Two adjacent globals are loaded as `lui $t2; lw $t2; lui $t3; lw $t3`
and stored back to the record from `$t2`/`$t3` at the end.

The m2c-shaped saved best (`*(s32 *)((s8 *)arg0 + K)` casts, one temp per value) was 2052. Its order already matched the
target's memory order, but the registers did not. The library chain (`prove_chain --families all --max-judged 0`, ten steps of
statement slides and lifetime families) reached 1325 and stopped.

The source change, and the measured result (fast_judge, then the app's compile_and_diff: matched). Each step was scored
in one statement order (the target's final order):
1. The record as a typedef read through members (`s->minX`), not casts: 5577 alone (casts with one temp per value: 2640).
2. The values the target keeps in `$t8` written as one local set seven times, including the plain copies
   (`t = gfxViewportMinY; s->minY = t;`), and the two `$t9` values as a second local: 2820 alone.
3. Steps 1 and 2 together: 85. Only 17 register rows were left, all in local-alloc's choices.
4. The adjacent pair as one 64-bit value: `extern s64` for the first global (a matched sibling clears it with
   `*(s64 *) &G = 0`), an `s64` temporary, and the record's pair read and written as
   `((struct { s64 w; } *) &s->f)->w` (or the member typed `s64`): 0.

Why, from the compiler's source (gcc-2.7.2-kmc-source):
- sched.c (`true_dependence`, `anti_dependence`, `output_dependence`): an access with `MEM_IN_STRUCT_P` and a varying
  address never conflicts with a fixed-address scalar. Member reads of the record can pass the globals' stores, and the
  other way round. Through casts they conflict, so the first scheduler's order is different, and so is every lifetime
  local-alloc reads.
- A local set more than once is a global pseudo. global.c colours it after local-alloc has given the single-set values
  `$v0`..`$t7`, `$s0`, `$s1`, so it lands in `$t8`/`$t9`. Splitting either local cost 1207 to 4807, and dropping the
  staged copies cost 2487.
- local-alloc.c `qty_compare_1`: priority = floor_log2(refs) * refs * size / life, and lifetimes are measured in the
  first scheduler's order. A DImode quantity has size 2, so the pair outranks the record's viewport words and takes
  `$t2`/`$t3`. As two words, the halves rank on their own and the viewport words take `$t2`..`$t6` in the wrong order.
  A small simulator of this rule reproduced the compiler's allocation of all 22 values from the `.sched` dump. Without
  the 64-bit pair, no order of the loads that keeps the stores in place gives the target's registers.
- sched.c also flushes its pending memory lists after 32 references (`flush_pending_lists`). The flush insn depends on
  every earlier memory op, which is a barrier set by the source's count of loads and stores.

Failed experiments that would otherwise be repeated:
- Natural per-field swaps (`t = G; G = s->f; s->f = t;`): 3730 to 13955, whichever order, spelling or temp scheme.
- A 1500-step random walk over legal statement moves from 85, and an exhaustive move-one-statement and
  move-one-declaration climb, both stayed at 85.
- `*(s64 *) &G` instead of retyping the global's declaration: 2002 to 2027, because GCC builds the address in a
  register (`lui; addiu; lw 0(r); lw 4(r)`). `*(s64 *) &s->f` for the record word: 30 (not a member access).

What is controlled evidence and what is one function: one function, matched. The edit table and the simulator are
measurements on it. The pinned library and the current decomp-repair main (590 built rules plus the default modules)
had no rewrite for step 4 or for the role-shared locals of step 2. Both are on the repair list: 1797934581-f5aa (the
drafted rule `swapped_word_pair_doubleword`, which needs a body guard so its declarations site can't fire alone) and
1797934581-7a44 (one shared local per target register role, offered with `expanded_field_record_view`'s record as one child).
