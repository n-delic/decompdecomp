---
title: agbcc flag OR around a zero store, and which of a parameter's two copies loads each field
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags: a 45-instruction record ticker: a loop that
counts a word field down and flips a bit of a byte through a pointer member, and an `else` that stores a zero word and
ORs two bits into a flag byte. `old_agbcc -mthumb-interwork -O2`. The prologue copies the parameter twice
(`adds r2, r0, #0; adds r3, r2, #0`); the counter is loaded through `r3`, the pointer member through `r2`. In the
`else` the target runs `movs r0, #0; movs r1, #4; ldrb r3, [r2]; orrs r1, r3; str r0, [r2, #0x20]; movs r0, #8; orrs r1, r0; strb`.

The source change, and the measured result before and after (scores, the judge used): from the saved best (a draft with
`void *arg0_2 = arg0;`), the app's judge: 445.
- `p->w = 0; p->f = (u8)(4 | p->f | 8);` written as `{ s32 z = 0; u32 t = 4; t |= p->f; p->w = z; t |= 8; p->f = t; }`:
  445 -> 20.
- Each field access moved to the name (parameter or copy) whose register the target loads that offset from: 445 -> 425
  alone, 20 -> 0 after the first.
Rules `thumb_or_chain_around_zero_store` and `thumb_copy_member_by_base_register` in decomp-repair do both.

Failed experiments that would otherwise be repeated: `p->f |= 4; p->w = 0; p->f |= 8;` (350 on a typed rewrite),
one-bit bit-fields (90-240), a zero local without the split flags (35). Rewriting the loop's `break` as a `return`
changes nothing.

What is controlled evidence and what is one function: one function and its identical twin (which the app retargeted
from the first). `held_zero_store_between_ors` covers the same compiler fact when the first OR is already staged.
