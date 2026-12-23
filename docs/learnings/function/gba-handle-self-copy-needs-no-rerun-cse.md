---
title: A handle resolved into one register and copied for later calls wants -fno-rerun-cse-after-loop
kind: function
compiler: old_agbcc -mthumb-interwork -O2 -fno-rerun-cse-after-loop
evidence: observation
date: 2026-12-23
---

A GBA state function (66 instructions): a heap handle is resolved from a global slot, its result (`r2`) reads two
members before the first call, and a copy (`r5`) reads and writes a callback member after a call. The m2c-derived
saved best scored 715. Compiler: old_agbcc `-mthumb-interwork -O2 -fno-rerun-cse-after-loop`.

Source changes, judged by the app's judge-worker:
- Typed structs and the staged resolve a matched sibling uses (`u32 p`, slot and anchor address locals,
  `do { base = *anchor; } while (0);`, `if (p) { p = *(u16 *)p; if (p & 0x10000) base = 0; p += base; }`), the
  flags and timer read through `((Mgr *)p)`, the callback through `self = (Mgr *)p`: 130 under plain -O2 with a
  one-shot loop round the copy.
- Under plain -O2 the second cse pass folds the copy into the handle, which then takes a saved register
  (`r4`) and crosses the call. With `-fno-rerun-cse-after-loop` the handle stays in `r2`: 110, then 30 with a held
  zero and an empty one-shot loop (`prove_chain.py --flags=...`: `literal_local_before_call`,
  `wrapper_boundary_shift`).
- Last rows: `obj->flags |= 4; obj->state = 0; obj->flags |= 8;` accumulates in the loaded byte's register. Staged
  as `u8 f = 4; f |= obj->flags; obj->state = 0; f |= 8; obj->flags = f;`: 0. decomp-repair
  `thumb_or_chain_around_zero_store` offers it (#4949).

Failed: `self` copies and swapped `p`/`self` spellings under plain -O2 (55 at best, registers only),
`-fno-cse-skip-blocks`, `-fno-cse-follow-jumps`, `-fno-expensive-optimizations`, `-O1`, agbcc.

That the second cse pass is what folds the copy is a hypothesis from the dumps and the flag's effect, not read in the
compiler source. One function; not a controlled test.
