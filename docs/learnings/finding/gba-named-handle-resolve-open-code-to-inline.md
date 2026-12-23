---
title: gba named handle resolve written in place hides a static inline resolver
kind: finding
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:
An actor state chooser (122 instructions) of a GBA game, `old_agbcc -mthumb-interwork -O2`. The target loads the two
globals' addresses first, then both words, adds the heap base in the handle's own register, and copies the parameter
into a second saved register for one late call.

The source change, and the measured result before and after (scores, the judge used):
App judge. Saved m2c draft 1490. Typed rewrite with the resolve in place
(`u16 *h = curHandle; u32 base = bank; if (h != 0) h = (u16 *)(*h + base);`) 570. The resolve as a `static inline`
taking `&curHandle, &bank`, with `do { base = *anchor; } while (0);` and the never-true
`if ((u32)entry & 0x10000) entry = 0;`, and `Obj *self = obj;` used for the late call only: 0.
From the 0 source: no dead test 550, no `self` copy 540, no `do`/`while` 25. From the 570 source: the dead test written
in place with the `do`/`while` and no helper 305.

Failed experiments that would otherwise be repeated:
`prove_chain --families all` on the draft stops at 1480 (1,515 children judged); on the typed source it stops at 320
(`entry_parameter_copy`). decomp-repair `thumb_named_resolve_open_to_helper` (#5165) writes the helper form and takes
the typed source from 570 to 0.

What is controlled evidence and what is one function:
The scores are single edits of one source on one function.
