---
title: kmc272 float table byte alias is a float subscript
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: observation
date: 2026-12-22
---

An N64 routine that draws a ring of model parts (104 instructions), `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g`,
judged with the app's judge. The saved best read a sine table through `u8 *tbl = gSineTable;` as
`*(f32 *)(tbl + (((x) >> 2) & 0x3E00))`.

- `((f32 *) gSineTable)[(((x) >> 2) & 0x3E00) >> 2]` (decomp-repair rule `table_byte_alias_float_subscript`): from the
  library chain's stalled state 138 -> 18.
- Then the matrix array, `s32 sp18[30]` passed as `&sp18`, two elements smaller
  (`call_buffer_stale_slot_trim`, which now takes `&name`): 18 -> 0.
- A typed rewrite (record array for the offsets, `for` loop, `f32 gSineTable[]`, `s32 mtx[27]`) was exact at the
  first compile; the record array was not needed.

Failed experiments: inlining the alias but keeping the byte sum (`*(f32 *)((s8 *) gSineTable + off)`) scored 995, and
`((f32 *) tbl)[off >> 2]` through the alias stayed at 120: it is the symbol's name in the subscript that matters.

Controlled: the scores above, one edit at a time. It is one function.
