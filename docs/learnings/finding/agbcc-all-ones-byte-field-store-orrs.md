---
title: agbcc stores -1 to a byte member as a load and orr
kind: finding
compiler: old_agbcc
evidence: observation
date: 2026-12-13
fix: A target's plain `movs r0, #1; negs r0, r0; strb` where ours loads the byte and `orrs`: store a local (`s32 neg = -1;`) through an index of a byte pointer, and write 0xFF the same way if it ORs too.
---

What the function (or case) looked like and the exact compiler and flags:
`old_agbcc -mthumb-interwork -O2`, a 42-instruction initialiser writing 0xFF and -1 into two byte members.

The source change, and the measured result before and after (scores, the judge used):
`p->a = 0xFF; p->b = -1;` compiled both as `ldrb; orrs; strb` (1235). `((u8 *)p)[0x15] = 0xFF;` plus
`{ s32 neg = -1; ((s8 *)p)[0x18] = neg; }` gave the target's two plain stores (0).

Failed experiments that would otherwise be repeated:
Changing the members' signedness (1235), casts `*((u8 *)p + n)` for both (910), a volatile member (490).

What is controlled evidence and what is one function: one function; why the member store ORs is not traced in the
compiler source (hypothesis: the bit-field store path for an all-ones value).
