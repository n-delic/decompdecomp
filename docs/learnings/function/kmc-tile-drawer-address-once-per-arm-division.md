---
title: A sprite tile drawer: a stored global's address built once, a division in each arm, statement order for sched1 (KMC GCC 2.7.2 -O2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

A 300-instruction N64 sprite tile drawer, built with KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2` (the function's
own profile; unchanged). It picks a tile step from the texture's pixel size, loads the texture, then draws in one of two
tiling loops. Scored by the app's judge: m2c draft 6009, then 0.

- Typed records for the sprite, texture and slot pool: 4635. The frame size was already right.
- Width and pixel-size locals, the loop limit's polarity, and the byte global stored and passed as `&G - 3` through
  one pointer (`p = &G; *p = v; f(p - 3, ...)`): 3400. Writing the store and argument back as two uses of the symbol
  costs 1225 on the matched source: GCC builds the address twice. decomp-repair rule
  `global_store_address_argument_pointer` (#4658).
- Loop A as `s += step` with a block-local next row: 2465. Loop B with `next = s + step; ...; s = next; y = ny;`:
  1505. In m2c's draft the compound assignment was inside the call argument. Rule
  `compound_assign_argument_next_local` covers 3180 -> 1505.
- `s + step > limit` operand order: 635 (the library's comparison families find this).
- `step = K / width` in each of the three arms instead of a `limit` local divided after the join: 565. jump.c
  had turned `if (c) x = A; else x = B;` into `x = A; if (!c) x = B;`, which put `limit` in the condition
  temporary's register. No library family does this yet (repair request queued for `branch_value_run_sink`).
- `s = (sp->s0 < 0) ? 0 : sp->s0;` instead of a copy and a guarded reset: 545 (the branchless slt/nor/and clamp).
  Rule `clamp_zero_ternary`.
- The palette entry read through a pointer local to the nested element (`e = &T[slot].entries[pal]; f(e->data, ...)`):
  60. Rule `nested_element_argument_pointer`.
- The `rows`/`cols` statements moved before the table lookup `step = D[width >> (4 - siz)]`: 0. The load order of
  width and siz follows sched1's tie-break (higher LUID first among equal priorities), and moving them changes the
  LUIDs. `typed_member_slide` finds the same step from 60.

Failed: one `limit` local divided once after an if/else-if/else (635 and worse); a function-level `y` reused by both
loops (3180); `if (s < 0) s = 0;` after the copy (565).

One function. Each rule was checked on its before-source (one child, scored by the judge) and on the matched source
(no child).
