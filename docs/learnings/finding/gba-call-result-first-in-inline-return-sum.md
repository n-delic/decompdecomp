---
title: gba random-range return writes the call first, and its resolver takes two addresses
kind: finding
compiler: old_agbcc -mthumb-interwork -O2
evidence: observation
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:
An actor state chooser (164 instructions) of a GBA game, `old_agbcc -mthumb-interwork -O2`: two random-range stores
between two u16 values, two animation changes, one handle resolve.

The source change, and the measured result before and after (scores, the judge used):
App judge and its standalone form. Saved m2c draft 3380. Typed rewrite with `static inline` random-range, resolver
and set-animation helpers: 2260 with a wrong member offset, 1265 with it corrected. In order:
- the heap base read as `D_03000000` instead of `*(u32 *)0x03000000` (a pool load, not `movs; lsls`): 285;
- `return RandN(b - a) + a;` instead of `return a + RandN(b - a);`, both arms: 285 -> 20 (on the resolver declaring
  its base first, 815 -> 20 the other way round);
- the resolver taking `&obj->link` and `&D_03000000`, with `do { base = *bank; } while (0);`: 10;
- `prove_chain` then added the never-true `if ((u32)h & 0x10000) h = 0;` (`thumb_handle_resolve_bit16_guard`): 0.

Failed experiments that would otherwise be repeated:
The two-address resolver without the `do`/`while` scores 540, and with the parameters in the other order 880.
`prove_chain --families all` on the source at 285 (96 children) and at 20 (96 children) finds no improving child.

What is controlled evidence and what is one function:
The scores are single edits of one source on one function. The first two edits are decomp-repair rules
`thumb_helper_iwram_base_read_symbol` and `thumb_return_local_plus_call_call_first` (RetroReversing/decomp-repair#5224).
