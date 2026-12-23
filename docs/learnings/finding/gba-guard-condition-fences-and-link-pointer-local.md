---
title: a guard's condition fenced without its body (old_agbcc -O2)
kind: finding
compiler: agbcc old_agbcc -mthumb-interwork -O2
evidence: observation
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags: a GBA object handler (`old_agbcc
-mthumb-interwork -O2`): an inline handle resolve, two inline animation-reset calls, then a stored callback called
indirectly. A typed rewrite reached 135 with only register rows.

The source change, and the measured result before and after (scores, the judge used): 135 -> 0 with all of these
together (app judge). A local `u16 **link = &obj->link;`; the resolve's dead bit 16 test
(`entry = (u16 *)(u32)*entry; if ((u32)entry & 0x10000) entry = 0;`), which gives `ldrh rN,[rN]; adds rN,rN,r0`;
`if (*link) {..}` as a goto past the block with only the test five one-shot loops deep (decomp-repair
`thumb_guard_condition_fences`; the plain `if` and the unfenced goto both score 115, the rule's child 0); and fences
of depth 1, 3 and 4 on three other statements. The `-dg` priorities (refs weighted by loop depth over live length)
had to order link > table pointer > zero > resolved handle.

Failed experiments that would otherwise be repeated: respelling the resolve's add, the anchor's type, a `switch` or
temporaries for the guard, and `prove_chain.py` with every family (stops at 80 from the typed source, 170 without
fences) all leave the registers rotated.

What is controlled evidence and what is one function: one function.
