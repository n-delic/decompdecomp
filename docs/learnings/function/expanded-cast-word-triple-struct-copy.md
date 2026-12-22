---
title: Three word temporaries with the last one in $a2, not the base register, are a 12-byte record copy (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

An 11-instruction N64 function (hydro-thunder/func_801FF980) copying three words from a record to another. Saved best:
`x = *(s32 *)((s8 *)p + 0x24);` (and 0x28, 0x2C) then the three stores, score 10: the third load reused the base
register (`lw $v0, 0x2c($v0)`) where the target has `lw $a2, 0x2c($v0)`.

The source change: one struct assignment, `*(Words3 *)((s8 *)q + 0x114) = *(Words3 *)((s8 *)p + 0x24);`, 10 -> 0 (app
judge). `s32 x, y, z` and `f32 x, y, z` members both match; the `do {} while (0)` of the saved best can go.

Why the permuter missed it: `word_temp_block_copy` reads `M2C_FIELD(p, s32 *, K)` and `*(s32 *)(p + K)`, not the
expanded `(s8 *)` cast. decomp-repair rule `expanded_cast_word_triple_copy` (#4452) adds that spelling; from the saved
best, its plain form (45) and its clean rewrite (45) its one child judges 0.

Failed experiments: none here; 100 automatic trials before had not reached it. One function.
