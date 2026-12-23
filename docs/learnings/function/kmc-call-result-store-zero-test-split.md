---
title: A call result stored and zero-tested in one expression hides the store's address from strength reduction (KMC GCC 2.7.2 -g)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: observation
date: 2026-12-23
---

A 135-instruction N64 entity-pool update: two loops over a table of 0x4C-byte records (one counting down with
`idx = i - 1`, one up), each calling a record's callback, then re-finding its cell and storing it. The target keeps the
stored member's address in a stepped register of its own (`lw $a0, 0($s4)` ... `sw $v0, 0($s4)`) in both loops.

With plain array subscripts and `cb(..) != 0 || (pool[i].cell = (s32) find(pool[i].cell, ..)) == 0` the load used
`%lo(symbol)($at)` and the store a second address formed before the call: 9336. Written apart,
`(cell = (s32) find(..), pool[i].cell = cell, cell == 0)`, it was exact (0, the app's judge); testing
`pool[i].cell == 0` instead of `cell == 0` was exact too. decomp-repair rule `call_store_zero_test_split`.

Tried and not enough (idx form, both loops): `e = &pool[idx]` and `s32 *node = &pool[idx].cell` pointer locals in
every placement reached 1219 at best. A pointer local set in the first loop's conditional arm was never reduced there,
because GCC 2.7.2's loop.c cannot express a constant offset plus a register invariant as a giv.

One function; no controlled experiment isolates the address-formation explanation.
