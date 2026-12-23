---
title: old_agbcc: a switch over a static inline setter that takes the member pointer (GBA, -O2)
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: observation
date: 2026-12-23
---

A 48-instruction GBA function sets a flag bit, then picks one of three animation numbers from a random value, then
runs one shared tail. In the target each arm of the compare tree is `ldr r1, [obj, #member]; movs r0, #n; b tail`, and
the tail starts at `movs r2, #0` before the stores. m2c writes that as a compare tree with a `goto` into the sibling
arm and leaves the member pointer assigned on one path only (the draft is a wrong program on the other two).

The source that matches is a `switch` whose arms call a `static inline` setter taking the member and the number
(`SetAnim(obj->anim, 6)`), and a one-bit bit-field store for the flag (`obj->flag_bit2 = 1`, not `obj->flags |= 4`):
score 745 (draft) to 0.

Failed experiments, each measured on this function:

- The tail written out in each arm of the switch, without a helper: 930, also with the bit-field.
- The setter taking the object and loading the member itself (`switch_arm_inline_helper`'s child): 870.
- The if-tree kept, with the setter: 1110.
- The setter's first store through a `char *` cast instead of a record member: 75.

The reason, as far as the listing shows it: with the member as a parameter the load comes before the constant in each
arm, so cross-jumping merges from the zero store on. This is one function, not a controlled test.
