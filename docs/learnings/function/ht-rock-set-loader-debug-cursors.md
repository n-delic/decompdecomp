---
title: a loader that fills twenty records from three stepped cursors is exact as plain typed C under -g
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-22
---

An 83-instruction N64 loader: it takes a heap mark and a pool mark, allocates one block (two words, twenty 0xB0-byte
records, twenty 0x14-byte motion records, a model handle) and fills the records in a counted loop. m2c's draft read two
unset locals (both callees were declared `void`) and stepped three cursors; its saved best was 975, 660 under `-g`.

Plain C with a record type and `for (i = 0; i < 20; i++) set->rocks[i]...` was 0 on the first compile under `-g`, the
profile of the nearest matched neighbours (the app's judge; applied to this function only).

The smallest edits from the old best, all under `-g`:

- `void_call_unset_v0_capture` (the allocation's result): 660 -> 1234.
- the heap mark kept across the pool mark call (rule `void_result_saved_across_next_call`): alone 860, both 1013.
- each cursor written as `base + K + i * stride` (all three together, counter in the `for` header or at the tail): 60.
  One cursor at a time is mostly worse (335, 1060, 1485 alone).
- the library's `store_before_local_sum`: 0.

So byte arithmetic off the counter is enough; record types are not needed. `base + i * stride + K` for the call
argument, with K added last, scored 1103: the constant goes before the product. One function.
