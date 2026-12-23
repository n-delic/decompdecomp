---
title: GBA: subtract the two globals directly, then take the copy (old_agbcc -O2)
kind: function
compiler: old_agbcc
evidence: observation
date: 2026-12-23
---

A 62-instruction GBA cursor step (old_agbcc -mthumb-interwork -O2). The target loads the address of B, then of A,
reads A's byte and then B's (`ldr r0,=B; ldr r1,=A; ldrb r3,[r1]; ldrb r0,[r0]; subs r0,r0,r3`).

m2c's draft copied A into a local first (`{ t = A; } a = t; d = B - a;`), which scored 70 with the two address loads
in the wrong order. Writing `d = B - A; a = A;` (or `d = B - (a = A);`) scored 0 (app judge).

Failed: a pointer local for B or for both (`u8 *p = &B;`) scored 1130 to 1220; all 1019 children of the existing repair
families scored 70 or worse.

One function, one controlled change. The rewrite is the library rule `difference_reads_copied_global`.
