---
title: A handle held in a record member wants both addresses in locals and a fenced base read
kind: finding
compiler: old_agbcc -mthumb-interwork -O2
evidence: observation
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:
A 144-instruction GBA actor routine, `old_agbcc -mthumb-interwork -O2`, that resolves a heap handle held in a record
member: `adds r1, #0x84; ldr r0, =BASE; ldr r6, [r1]; ldr r0, [r0]; cmp r6, #0; beq; ldrh r6, [r6]; adds r6, r6, r0`.

The source change, and the measured result before and after (scores, the judge used):
App judge. The plain typed resolve (`u16 *h = a->f; u32 base = G; o = h; if (o) o = *(u16 *)o + base;`) scored 20.
`u16 **slot = &a->f; u32 *bp = &G; o = *slot; do { base = *bp; } while (0);` then the two-statement resolve with the
dead bit 16 test: 0. decomp-repair `thumb_handle_resolve_member_slot_fenced` (#5189) writes it.

Failed experiments that would otherwise be repeated:
Without the loop the handle loads after the base or the member's address lands in `r0` (585 to 1235). Staged and
fenced but without the dead test the offset takes a second register (10). `prove_chain --families all` stopped at 20
on the plain resolve (677 children) and at 1700 on the machine draft (2273 children).

What is controlled evidence and what is one function:
One function.
