---
title: GBA handle resolve whose inner beq lands on the b past the null arm (unsolved)
kind: finding
compiler: old_agbcc -mthumb-interwork -O2
evidence: observation
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

old_agbcc -mthumb-interwork -O2. A handle resolve: `cmp r1; beq NULL; ldr r0,=0x03000000; adds r2, r1; ldr r0,[r0];
cmp r2; beq L; ldrh r2; adds r2, r0; L: b JOIN; NULL: movs r2, #0; JOIN:`. A conditional branch lands on an
unconditional `b`. About 20 open functions of this game have it and none of its 667 matched functions.

The source change, and the measured result before and after (scores, the judge used):

Unsolved. Closest: a macro `ap = anchor; do { e = *slot; } while (0); base = *ap; if (e) { e = *e; if (e & 0x10000)
e = 0; e += base; }` under `if (*slot) RESOLVE else e = 0;`, -O1: 10 (only the branch target). -O2 1005,
-O2 -fno-rerun-cse-after-loop 15.

Failed experiments that would otherwise be repeated:

Returning inline functions (the copy lands after L instead, 230), ternaries, switch/goto/loop/do-while wrappers,
duplicated tails in both arms, agbcc and old_agbcc at -O1/-O2/-O3 with common flags. Inline asm is refused by the judge.
jump.c follows a jump to a jump unless a note sits between the `b` and its barrier; no C tried produces that.

What is controlled evidence and what is one function:

One function worked; the count of functions with the shape is from a scan of the open targets.
