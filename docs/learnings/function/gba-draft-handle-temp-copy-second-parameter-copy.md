---
title: A GBA draft that loads the handle into a temporary and reads its offset at the wrong width
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-23
---

A 74-instruction event handler. The target loads the handle slot and base addresses, then both values, then the
offset into the handle's own register (`ldrh r5, [r5]; adds r5, r5, r0`), keeps the parameter in r4 and a second copy
of it in r6, and uses the copy for two member accesses. The m2c draft had `temp = *(u16 **)SLOT; p = temp;` and read
`*(s8 *)p`, a signed byte where the target loads a halfword (a different program).

Measured with the judge:

- The draft as saved: 795. A typed rewrite with a plain `if (p) p = (u16 *)(*p + base);` went to 100 and, with the
  usual fences, stalled at 15-20: old_agbcc folded the load into a third register.
- The resolve with slot and base addresses in locals, the base read in `do { } while (0)` and a dead bit 16 test of
  the loaded offset (nothing is emitted for it) put the halfword load in the handle's own register; then
  `prove_chain.py --families all` closed the register swap with `local_weight_ladder` (65 -> 0). The dead test is what
  `thumb_handle_resolve_draft_staged` writes; decomp-repair #4967 makes it take the temporary-copy draft (795 -> 460).
- From there `parameter_second_copy` (70) and `local_weight_ladder` (5) stop with one row, a member store that reads
  the parameter and not the copy. Moving that use too is worse by itself (65); `parameter_read_scope` then gives 0.

Failed on the way (all 20 or worse): a `u32`, `u16 *` or record pointer for the handle, `p += base` in a one-shot
loop, the offset load in its own loop, an empty loop between load and add, the resolve as an inline returning the
pointer (the return takes another register: 1525).

The scaffolding the match keeps: nested one-shot loops around the copy and around a few statements, and the dead bit
16 test. One function; the width fix and the dead test agree with earlier handle resolves in the same game.
