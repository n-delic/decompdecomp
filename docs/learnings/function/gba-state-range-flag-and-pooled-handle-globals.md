---
title: GBA object state with a 0/-1 range flag and a handle resolved from two pooled globals
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: controlled
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

A 126-instruction GBA object state function, `old_agbcc -mthumb-interwork -O2`. The target loads two pool addresses
before either value (`ldr r1, =slot; ldr r0, =base; ldr r5, [r1]; ldr r0, [r0]`), resolves a heap handle in the same
register (`ldrh r5, [r5]; adds r5, r5, r0`), builds a range flag as 0 or -1 (`ldrh r2, [r2, #0xe]; movs r3, #0; ...
subs r3, #1; cmp r3, #0`), then sets and clears single bits of the object's byte 0x28.

The source change, and the measured result before and after (scores, the judge used):

Typed record with bit-field flags and `extern` globals: 1800 (app judge). Then, each needed (removing one alone):

- address locals `slot = &D_A; anchor = &D_B; e = *slot; ... base = *anchor;`: 25 without;
- `do { base = *anchor; } while (0);`: 25 without (`loop_weight_scope` adds it);
- the dead `if ((u32)e & 0x10000) e = 0;` between the halfword load and the add: 10 without;
- `do { ... } while (0);` round everything after the resolve: 85 without (`guarded_body_scope` adds it);
- the range flag as a `static inline` predicate (or a statement expression) that copies the value first: 60 with a
  plain `r = 0; if (..) r--;`.

All together: 0.

Failed experiments that would otherwise be repeated:

The resolve as a `static inline` helper returning the pointer keeps an extra register copy (about 1800). Every
spelling of the offset's add compiles the same without the dead test (10).

What is controlled evidence and what is one function:

One function; each ablation changed one thing in the matching source. The flag, the address locals and the split
cast form of the dead test are now decomp-repair rules `thumb_minus_one_range_predicate`,
`thumb_two_global_address_locals` and `thumb_handle_resolve_bit16_guard`.
