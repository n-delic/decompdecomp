---
title: A zero-terminated line table walked beside a counter is indexed by the counter, not a stepped cursor
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-23
---

A 179-instruction HUD text drawer (N64, KMC GCC 2.7.2; `-g` added to the function's profile by an exact
`compiler_experiments` trial). m2c gave a `char **` cursor stepped beside the line counter, with the step repeated
before every `goto next`.

- `for (n = 0; lines[n] != 0; n++)` with `lines[n]` everywhere, the cursor gone: GCC makes the pointer itself and sets
  it after the guard and the hoisted record offset (735 -> 125, app judge; rule
  `sentinel_cursor_beside_counter_index_for`).
- Three adjacent externs read at `arg0 * 0x10` written as `Request D[arg0].member` records: 125 -> 5.
- `*(s32 *)((u8 *)entries + gStatePending * 8 + 4)` adds index first; `(gStatePending << 3)` adds the base first,
  as the target does: 5 -> 0 (`byte_sum_index_shift`). `entries[gStatePending].value` and other casts stayed at 5.
- The inner control-character loop stays a `goto` loop: as `for (;;)` GCC hoists its compare constants into saved
  registers (2447 against 195 for the same source).

One function; no controlled test beyond it.
