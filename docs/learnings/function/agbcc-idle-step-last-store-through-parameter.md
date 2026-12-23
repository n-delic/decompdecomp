---
title: agbcc idle step last store through parameter
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: observation
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags: a 76-instruction GBA object state setter
(`old_agbcc -mthumb-interwork -O2`): a handle resolve, the sprite's animation reset, a facing choice that sets or
clears one flag bit, then three field writes and two function pointers. The target keeps the object in two saved
registers (`adds r4, r0` then `adds r5, r4`): the last flag byte is reached through the copy, the stores after it
through the parameter.

The source change, and the measured result before and after (scores, the judge used): from a typed rewrite that used
a copy `obj = arg0` for the whole tail (the app's judge), 450; the last store (`arg0->m50`) through the parameter, 20;
all three trailing stores through the parameter, 80 (with the bit-field writes through `obj`); then a dead
`if (p & 0x10000) base = 0;` after the handle's halfword load, 0. The library's
`thumb_handle_resolve_bit16_zero_base` offers that test; decomp-repair #5110 adds the last-store step to
`parameter_copy_access_swap`, and the two rules chained go 450 -> 20 -> 10 -> 5 -> 0.

Failed experiments that would otherwise be repeated: `p = *h + base`, `base + *h` and a `do { } while (0)` around the
two statements of the resolve all stop at 10 (`ldrh r1; adds r3, r1, r0` for the target's `ldrh r3; adds r3, r3, r0`).

What is controlled evidence and what is one function: one function; each score is a single controlled edit on it.
