---
title: gba state callback handle compare volatile
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

A 76-instruction GBA state callback (`push {r4, lr}`): a handle rebased on a base word (both addresses loaded first),
then two compares of the object's counter with the resolved record's counter, each arm storing a callback, the last
arm calling two functions and setting three state bytes. Machine drafts were stuck at 1540 (10 attempts);
`prove_chain.py --families all` found nothing among 616 children. `old_agbcc -mthumb-interwork -O2`.

The source change, and the measured result before and after (scores, the judge used):

- A typed rewrite (records, one `o->m20 = f;` per arm): 1540 -> 790.
- The handle and base slots as pointer locals, `t = (T *)*hp; do { base = *bp; } while (0);`, the offset loaded into
  `t` itself and rebased in place, with the dead `(u32)t & 0x10000` test before the add, and both members of the first
  compare read as `*(volatile __typeof__(o->m) *)&o->m`: 0 on the app's judge.
- Without the volatile read of either side the score was 375 or 395; without the fence on the base read 25; without
  the dead test 10 (`ldrh r1, [r2]; adds r2, r1, r0`).
- The permuter's route from the saved draft: `nullable_offset_resolve`, `rule:resolve_entry_call_written_out`,
  `rule:member_compare_volatile` (new, decomp-repair #5048; 1135 -> 225), then `prove_chain.py --families all`
  (`thumb_code_symbol_value_address`, `local_weight_ladder`) reached 0.

Failed experiments that would otherwise be repeated:

- A `static inline` resolve helper returning its own pointer (the address helper of `nullable_offset_resolve`) stayed
  at 515 in the typed source: the target keeps the handle and the result in one register.
- A separate result variable for the handle and the rebased pointer (`h` and `t`): 405 to 1100 depending on the rest.
- `*(volatile u16 *)t` for the offset read: 15.

What is controlled evidence and what is one function:

One function; each row above was scored by the app's judge (isolated or submitted). The volatile reads, the loop and
the dead test are scaffolding, not the game's own C.
