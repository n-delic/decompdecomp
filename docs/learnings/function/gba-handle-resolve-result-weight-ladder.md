---
title: a GBA handle resolve plus a weighted result local (old_agbcc)
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: observation
date: 2026-12-23
---

An 82-byte GBA object dispatch: a halfword handle read from a named slot and rebased on a heap base, a flag test, then one
of two calls whose result is returned (0 when the flag is set).

The target loads both addresses before either value, loads the offset into the handle's own register
(`ldrh r4, [r4]; adds r4, r4, r0`), and keeps the result in r3 with the resolved pointer in r4.

The source change, judged by the app (`decomp judge-worker`), from the plain typed C (620):

- the resolve staged: slot and base addresses in locals, the base read in `do { } while (0)`, and a dead
  `if ((u32) p & 0x10000) p = 0;` between the load and the add (compiles to nothing for a u16 offset, but its label stops
  combine folding the load into the add): 65;
- the result local weighted: the block in one one-shot loop, each arm's assignment in three, `return result;` in four: 0.

The wraps only pay together: the greedy weight families find no step from 65. Failed: the guard spelled as
`p > 0xFFFF`, `p == 0x10000` or `p >> 16` (kept as code, 1490 and up); wraps with no dead guard (10, the load stays in a
third register).

Repairs: `thumb_handle_resolve_draft_staged` (its named-extern site) and `thumb_result_return_weight_ladder`
(decomp-repair #4911, #4914). From the machine draft: `ram_address_symbol_inline` (635), the first (80), the second (0).
The wraps are scaffolding that stands for reference counts, not known source. One function.
