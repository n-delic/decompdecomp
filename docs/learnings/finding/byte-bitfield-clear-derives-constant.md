---
title: A byte mask derived from the constant just stored (movs 0xf, subs 0x12) is a bit-field clear after a struct member store
kind: finding
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-04
---

What the function (or case) looked like and the exact compiler and flags: two sibling GBA state setters (44 and 48
instructions), `old_agbcc -mthumb-interwork -O2`, saved best 200. The target stores 0xF to a byte, steps the pointer back
3 and masks that byte with a constant derived from the 0xF (`movs r0, #0xf; strb; subs r1, #3; subs r0, #0x12; ldrb; ands`).
Ours loaded `movs r0, #0xfd`.

The source change, and the measured result before and after (scores, the judge used): two edits together, in the app's
judge worker: the 0xF stored through a one-member struct (`((struct { u8 v_; } *) &X)->v_ = 0xF;`) and `*p &= -3;` written
as `((struct { u8 lo_:1; u8 f_:1; u8 hi_:6; } *) p)->f_ = 0;`. 200 -> 0 on both. Family: decomp-repair `byte_mask_bitfield`: the third of its
five children from each saved best judged 0, and the app recorded both as matched.

Failed experiments that would otherwise be repeated: the bit-field alone (1261: the constant is `movs r0, #3; rsbs`, one
instruction longer, because the stored 0xF was not reused); the member store alone (200); `int t = -3 & *p; *p = t;`
(1261); an `int` local reused for 0xF and -3 with the address in a local first derives the constant but swaps the two
registers (45); two 4-bit members for the 0xF store (1860). The neighbouring `movs r0, #0xf7` clear of another byte is a
plain `& 0xF7`, not a bit-field: apply the rewrite one byte at a time.

What is controlled evidence and what is one function: each half was removed alone on one function. That the member store
leaves the constant known to the compiler as a word (so a later word constant is derived from it) is a hypothesis, not
checked in the compiler source.
