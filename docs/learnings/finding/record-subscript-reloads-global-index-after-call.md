---
title: An index global loaded and scaled again after a call means every use is a record subscript (SN GCC 2.7.2)
kind: finding
compiler: sn-n64-272-0006 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-21
---

What the case looked like: a 94-instruction N64 save-menu handler. It passes four members of the selected save record to
a storage request, then tests and reads two more members after that call. The target keeps `%hi` of the index global and
the table's address in saved registers, and after the call loads the index and multiplies it by 0x38 again
(`lw $a0, %lo(G)($s1); sll; subu; sll; addu $a0, $v1, $s0; lbu $v1, 0x37($a0)`). The saved best had one
`ent = table + G * 0x38;` for both halves, so it kept the element's address in a saved register across the call.

The source change (the app's judge, 1650 under SN build 0004 -> 0 under 0006):

- scaffolding out (fences, an unused `long long`, base-pointer locals), judged under build 0006: 1620;
- no element pointer: each use written as `table[G].member` through one record type of 0x38 bytes: 195. The compiler
  shares the address among the arguments before the call by itself and computes it again after the call;
- `flags |= 0x6A;` before the pointer copy it was written after: 0 (1425 alone).

Under build 0004 the exact source scores 2418, worse than the old best there, so the earlier attempts, all judged under
0004, could not show it was right.

Failed experiments that would otherwise be repeated, each in place of the subscripts:

- a typed local, `Rec *ent = &table[G]; ent->member`: 1620, the same as raw bytes;
- the subscript as raw bytes, `*(T *)(table + G * 0x38 + k)`, or as byte rows, `((u8 (*)[0x38])table)[G][k]`: 2497;
- the raw element local set again after the call: 2062.

In the exact source the event word also needs a member array, `slots.f[i]`: as `*(s32 *)((char *)&slots + i * 4 + 0x28)`
it is 1065. With the slot table's base held in a local, as m2c wrote it, the raw read is exact too.

What is controlled evidence and what is one function: the scores are one function. The reading (a member reference
through a varying address is not taken to alias the global stores around it) fits `sched.c` but was not traced here.

Permuter: `allocation_lever` closes 195 -> 0. The first step has no family: `element_pointer_direct_index` stops at a
call and at raw byte pointers (repair request 1797882337-2e3f).
