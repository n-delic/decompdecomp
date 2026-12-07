---
title: member array store run in offset order
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: observation
date: 2026-12-07
---

What the function (or case) looked like and the exact compiler and flags:

A 510-instruction N64 task in a slot-loaded code bank (KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2 -g`). It spawns up
to ten bouncing objects with a shadow and a glow effect each, then updates them every frame. A matched sibling task
(441 instructions, one object) has the same record types and per-frame body. The init loop fills an AABB as
`Vec3 bounds[2]` at +0x1A8. The target stores it as `[0].y, [1].x, [1].y, [1].z, [0].x, [0].z`, which is the order m2c
copies.

The source change, and the measured result before and after (scores, the judge used):

- A hand rewrite from the sibling's matched C: typed records, a group record with three 10-slot pointer arrays, real
  `for` loops, `continue` for the empty and freed slots, and a `for (j = 0; j < 4 && puff != NULL; j++)` overlap scan that
  `break`s on a hit. This took it from 14762 to 960 (`fast_judge.py`, the app's judge-worker).
- Two globals with no data relocation in the target (a frame index at 0x80127A24 and a colour table at 0x8005A310)
  written as raw-address macros: 960 to 360. `gLinkedActors` stayed an `extern`: the judge links it to the same bytes
  and only labels the row.
- The six `bounds` stores in memory order (`[0].x, [0].y, [0].z, [1].x, [1].y, [1].z`): 360 to 0. A grid over the
  six lines found four orders at 0, and each keeps the two `-25.6f` stores of element 0 ahead of element 1. With
  m2c's order, the model pointer load (`lw $a2, 4($s1)`) is scheduled after the `102.4f` constant build instead of
  before it.

decomp-repair `member_array_store_order` sorts such a run (`p->arr[k].m = <pure value>;`, three or more lines, at
least two elements) into element-then-declaration order. `member_store_declaration_order` only sorts runs that share
one base (`p->arr[0]`), so it splits this run into pieces and never moves it.

Failed experiments that would otherwise be repeated:

- Grids over `pos.x/y/z` against the whole bounds block (24 orders): the best was 360, the starting score.
- A raw-address macro for `gLinkedActors` (`((Puff **)0x8009E928)[j]` and three byte-arithmetic spellings): 696. loop.c
  moves the constant out of the outer loop and spills it, which makes the frame 8 bytes larger. An asm label
  (`__asm__("0x8009E928")`) is refused by the judge.
- `prove_chain.py --families all` on the 360 source: no child improved it within the first 400 judged.

What is controlled evidence and what is one function:

This is one function. The 0 is confirmed in the app. The store-order effect is a scheduler tie that the source order
breaks, so the rule is a hypothesis to try ("write m2c's scheduled constant stores back in offset order"), not a
compiler fact.
