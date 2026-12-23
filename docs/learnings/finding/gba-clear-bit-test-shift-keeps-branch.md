---
title: GBA: a clear-bit test as a right shift keeps the branch, and the resolved table entry goes straight into its variable
kind: finding
compiler: old_agbcc -mthumb-interwork -O2
evidence: observation
date: 2026-12-23
---

An 82-instruction GBA sprite-state callback (saved best 100, app judge), matched to 0.

The target keeps `movs r1, #0; ... ldrb; lsls r0, r2, #0x1c; cmp r0, #0; blt; movs r1, #1`.
`x = 0; if ((s32) (flags << 0x1C) >= 0) x = 1;` is turned into a branchless `mvns; lsrs r0, r0, #0x1f`.
`if (!(flags << 0x1C >> 0x1F)) x = 1;` keeps the branch (rule `sign_bit_clear_test_shift_right`).

A null-checked table entry rebased through two addresses: written out in the body with pointer locals
for both addresses, the entry loaded into the result variable itself (not an inlined helper's own pseudo),
100 -> 85 (rule `resolve_entry_call_written_out`), then `loop_weight_scope` on the base read gives the
address registers: 25 -> 0.

Each alone: shift test 100 (no change); dropping the search's `do { (void)&t; ... }` scaffolding alone 1005;
both 40. A bit-field (`u8 b3:1`) spelling compiles to `movs #8; ands` and never matched.
One function; no controlled test.
