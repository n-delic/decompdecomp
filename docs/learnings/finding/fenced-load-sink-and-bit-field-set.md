---
title: A fenced pointer load sunk past a store, with a flag bit set through a bit-field
kind: finding
compiler: old_agbcc -mthumb-interwork -O2
evidence: observation
date: 2026-12-05
---

What the function (or case) looked like and the exact compiler and flags:

A 20-instruction field setter of a GBA game (`old_agbcc -mthumb-interwork -O2`): sets bit 4 of a flag byte, stores 2
at +4, loads a pointer from +0x18 and stores 2, 0, 0 into its bytes, clears bit 3 of another byte, stores 0 at +0x20.
The target shares one zero register for every zero store (`movs r3, #0` right after the first store) and loads the
pointer after the +4 store. The saved best (60) had the load in a `do { } while (0)` fence above that store and the flag
set as `m0 = (u8) (0x10 | m0)`.

The source change, and the measured result before and after (scores, the judge used):

Exact (app judge, `compile_and_diff`) with three edits together:

```c
a->f4 = 1;            /* u8 b0:4; u8 f4:1; u8 b5:3; */
a->m4 = 2;
b = a->m18;           /* out of its fence, after the store */
b->m8 = 2;
b->m9 = 0;
b->mB = 0;
b->mC &= 0xF7;
a->m20 = 0;
```

- The bit-field set (`byte_mask_bitfield`'s child) alone: 60 -> 60. With the plain `|= 0x10` form the zero constant
  is materialised first, ahead of the flag update (210 with the load in place); with the bit-field it comes after.
- The fence opened in place: 60. Sunk below the `+4` store (`assignment_at_use` on the opened statement): 0 with the
  bit-field, 210 without it.
- `b->mC &= ~8` (and a one-bit bit-field clear) costs a row: agbcc derives the mask `-9` from the 2 still in a
  register (`subs r1, #0xb`); the target loads `movs r1, #0xf7`, which `&= 0xF7` gives.

Failed experiments that would otherwise be repeated:

- Natural struct C with `|= 0x10` in any statement order (load before or after the store, `a->m18->f` chains,
  a block-scoped pointer, `b->m8 = a->m4`): 210 to 545.
- m2c's `M2C_FIELD` stores: the zeros are not shared at all (640).

What is controlled evidence and what is one function:

One function. `prove_chain --families all` found no step from 60: the bit-field and the opened fence are each
neutral, and `assignment_at_use` never looked inside a fence. decomp-repair `fenced_assignment_at_use` opens a
one-statement fence and offers `assignment_at_use`'s moves of that statement in one child.
