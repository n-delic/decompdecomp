---
title: zeroed result local before field store
kind: function
compiler: KMC GCC 2.7.2 -O2 -g
evidence: observation
date: 2026-12-23
---

A 47-instruction bump allocator: it advances one cursor by a 0x24-byte record, fills the record, stores where a
second cursor stood into a field, advances that cursor and returns the old value. KMC GCC 2.7.2
`-G0 -mips3 -mgp32 -mfp32 -O2 -g` (the function's default profile lacked `-g`).

The source change: the returned value goes through a second local declared zero, `s32 result = 0;`, then
`result = start; p->start = result; ...; return result;`. The target has `move $v0, $s2; sw $v0, 0x18($s0)`.
Measured with the app's judge: 265 (one local) to 0.

Failed: one local returned and stored (265); a second local with no initializer (265, folded away);
reusing the pointer-bump local (130); `return p->start` (405).

One function; decomp-repair rule `zeroed_result_local_field_store` carries the edit.
