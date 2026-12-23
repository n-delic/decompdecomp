---
title: A heap handle's inline resolve helper reads the slot, not the value, and a chained zero store is two statements
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: observation
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

A 56-instruction GBA sprite setup (`old_agbcc -mthumb-interwork -O2`): a handle returned by a call is stored in a global,
rebased when not null (`p = *p + base`), then its record's flag bytes are set and two globals cleared. The saved best,
a search's staged m2c draft, scored 155.

The source change, and the measured result before and after (scores, the judge used):

- A `static inline` handle helper taking the **slot's address** (`u16 **slot`, `entry = *slot;` inside) after
  `G = alloc();`: exact. The same helper taking the value (`resolve(G, &base)`) scores 75: the address of the base and
  the copy of the handle load in the other order. `call_argument_result_local` takes the value form to 0 on its own.
- From the staged best, `A = B = 0;` written as `A = 0; B = 0;` (the order the target stores): 155 -> 85. The block
  `T *t; t = (void *) base; v = *v + (u32) t;` written `v = *v + base;` is what lets `nullable_offset_resolve`
  give a child at all; together the chain reaches 0. JSON rules `staged_block_base_rebase_unstage` and
  `literal_store_triple_chain_split` (RetroReversing/decomp-repair#4812).
- The helper's `if ((u32)entry & 0x10000) entry = 0;` is needed (10 without it). It is a fence, not the game's C: no
  `u16` offset sets that bit.

Failed experiments that would otherwise be repeated:

`D_A = D_B = 0;` kept as a chain (145 from a clean source); the assignment inside the call argument
(`resolve(G = alloc(), ..)`, 75); a plain `base = *anchor;` without the `do { } while (0)` in the value form (75; with
the slot form it is not needed).

What is controlled evidence and what is one function: one function, measured in the app's judge.
