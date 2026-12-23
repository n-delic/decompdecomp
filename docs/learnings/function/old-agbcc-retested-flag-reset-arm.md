---
title: a timer field retested as a direct read, and a flag byte reset by two ORs around a zero store (old_agbcc, 665 -> 0)
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-23
---

A 46-instruction GBA handler: if a halfword timer is nonzero, set or clear one bit of a sprite's byte; otherwise
store 1 to a global flag, reset two flag bits around a zero store, and call a two-argument state setter.

The source change, and the measured result (app judge): the m2c draft scored 665. Written with records: 210 once the
timer was read directly (`if (o->timer != 0) { if (o->timer & 2)`) with a literal `0` stored after it, and 0 once the
global flag was set through a block local (`{ s32 one = 1; D = one; }`, so the value is loaded before the address).
On the draft itself five edits are each worse or neutral and exact only together (AB 635, BC 670, ABCF 210, ACEF 615,
ABCEF 0): read the field instead of the temporary; drop the stray first argument of the call (the target puts the
literal in r0); the flag literal local; the do-while temporary as `|=`, store, `|=`; the comma-temporary mask as a plain
`& 2`.

Failed experiments that would otherwise be repeated: a `u16`/`s32` local for the timer (a `ldrh` into another register
and no copy), `obj->flags |= 0xC`, and `prove_chain --families all` from the draft (380 children, none better).
`narrow_widening` alone on the draft with the other four edits reaches 10 (the mask's operands reversed).

What is controlled evidence and what is one function: one function. decomp-repair rule
`arm_retested_flag_word_reset_arm` writes all five as one child (#4931).
