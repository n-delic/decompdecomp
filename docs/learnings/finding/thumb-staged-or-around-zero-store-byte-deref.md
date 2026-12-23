---
title: two flag ORs around a zero store need two `|=` statements through a byte pointer
kind: finding
compiler: old_agbcc -O2
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags: a 28-instruction Thumb handler
(`-mthumb-interwork -O2`). After a call, the target sets a flag byte at offset 0 as `movs r0, #4; ldrb r1, [r4];
orrs r0, r1; movs r1, #0; str r1, [r4, #0x20]; movs r1, #8; orrs r0, r1; strb r0, [r4]`. The saved draft staged one
combined OR in a `u8` temporary, stored the zero, then wrote the temporary back.

The source change, and the measured result before and after (the app's judge): write two compound ORs around the
store and read the byte as `*(u8 *)p`, or as two one-bit fields: `*(u8 *)p |= 4; p->m20 = 0; *(u8 *)p |= 8;`.
520 -> 0.

Failed experiments that would otherwise be repeated: the two `|=` on the struct member `p->m0` score 70 (the zero is
loaded before the byte); the byte pointer alone with the combined OR stays at 520. Holding the other constant store
(`*(s8 *)0x03003C80 = 1`) in an `s32` or a `u8` local made no difference.

What is controlled evidence and what is one function: one function, with the two halves undone separately.
decomp-repair `thumb_or_chain_around_zero_store` (#4908) makes the fix from the staged draft.
