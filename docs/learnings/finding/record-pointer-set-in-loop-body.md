---
title: a record pointer set from the counter in the loop body leaves the last member without its own giv
kind: finding
compiler: KMC GCC 2.7.2 -O2 -g
evidence: controlled
date: 2026-12-23
---

A 46-instruction free-slot search over three 0x20-byte records: `for` with a `u32` counter, the test on
`table[i].active`, and the found arm storing through a record pointer around a call, then returning it. The target tests
through `lui; addu` with a byte offset, holds one record pointer in `$s0`, and after the call stores the last four
members through a copy of it in `$v0`.

With `slot = table;` and `slot++` in the `for` header (`for (i = 0, slot = table; i < 3; i++, slot++)`) loop.c adds a
second giv pointing at the last member (`addiu $s1, $s0, 0x1c`) and stores the others at negative offsets from it, with
a third saved register and a larger frame: 1267 under the app's judge. With `slot = table + i;` as the first statement
of the loop body and the test still written `table[i].active`, it is exact (0). The library's `counter_slot_pointer`
makes that edit.

Also tried: `slot++` at the end of the body (1682), and no pointer at all, `table[i].member` everywhere (4195).

Controlled: the two sources differ only in where the pointer is set. One function so far.
