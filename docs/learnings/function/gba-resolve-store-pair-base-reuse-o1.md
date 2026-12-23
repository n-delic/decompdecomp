---
title: a GBA handle resolve with two member stores reuses one local for the base and a member pointer (old_agbcc -O1)
kind: function
compiler: old_agbcc -mthumb-interwork -O1
evidence: verified
date: 2026-12-23
---

A 26-instruction function that calls an allocator-like helper, resolves the returned handle
(`if (h) h = *h + base`), stores two `u16` values through `obj->member18` and returns the handle. The target has
`adds r4, r1; adds r5, r2; lsls/lsrs` before the `bl`, then `ldr r2, =0x03000000; adds r1, r0; ldr r2, [r2]`.

Exact with: `-O1` for this function (the default `-O2` scores 700 -> 495 at best, `-O1` 700 for the same draft); a
leading parameter handed on to the callee; the two `u16` parameters widened into `int` locals before the call and
copied back into `u16` locals after it; `u32 word = (u32)&base; u16 *entry = *slot; word = *(u32 *)word;`; `word`
reused for the first member pointer and `entry` for the second; `return h`. Judge: the app's `compiler_experiments`
and `compile_and_diff`, 0.

Failed: `static inline` setter spellings at -O2 (stopped at 15), stores without reusing `word`/`entry` (430-590 at -O1), widening
skipped (625), no `return` (590). The matched sibling on the same project (one constant store) has the same `word`
reuse (`resolve_entry_store_and_return`). Library rule: `thumb_resolve_store_pair_return_handle`.

One function: the scores are from it alone.
