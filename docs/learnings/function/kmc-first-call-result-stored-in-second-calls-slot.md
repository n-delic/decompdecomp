---
title: A store in the second call's delay slot takes the first call's result
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 29-instruction N64 pool setup, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2 -g` (as its matched neighbours): two
calls to the same allocator, the target storing `$v0` in the second call's delay slot (`jal f; sw $v0, 0($s0)`), then
reading the word back and storing the second result. The saved best had the first call discarded and `*p = temp` after
the second, through a `volatile s32 *`.

The source change, and the measured result before and after (scores, the judge used):

`*p = f(); temp = f(); D = temp;` through a plain `s32 *p`, under `-g`: 220 (saved best, no `-g`) -> 60 (`-g`) -> 0.
The slot store runs before the second callee, so it can only hold the first call's result: the old source was also
wrong about what it stored, not only about its order.

Failed experiments that would otherwise be repeated:

The store moved to the first call with the pointer still `volatile`: 160 (a volatile store is not put in a delay slot).
Direct accesses to two separate scalar symbols with no pointer local: 1376 (the address is not kept in `$s0`). The
library's families from the saved best under `-g`: 100 children, none below 60.

What is controlled evidence and what is one function:

One function, judged by the app (compiler trial applied for this function). decomp-repair rule
`call_slot_prior_result_store`.
