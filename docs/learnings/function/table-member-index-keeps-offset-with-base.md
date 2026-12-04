---
title: A table at a fixed offset read by index: the target adds the offset to the base register
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-04
---

What the function (or case) looked like and the exact compiler and flags:

A 39-instruction leaf of a GBA game that loads a pointer from a table 0xC bytes into its second argument, indexed by a
byte, and compares two positions. The saved best (score 5, one register row) had every instruction but one: the target
adds the constant to the register holding the base (`adds r1, #0xc; adds r1, r1, r0`), ours added it to the scaled
index (`adds r0, #0xc; adds r1, r1, r0`).

The source change, and the measured result before and after (scores, the judge used):

`addr = (char *)(base + 0xC + (idx * 4)); p = *(s32 *)(addr);` written as the structure's array member,
`p = ((struct { char pad[0xC]; s32 a[1]; } *)(base))->a[idx];`: 5 -> 0 (the app's judge, byte-identical). The same
one edit on the saved best is decomp-repair `base_offset_member_index`.

Failed experiments that would otherwise be repeated (all judged on the same saved best):

- Reordering the sum: index before the constant 250, `(idx * 4) + (base + 0xC)` 15, `base += 0xC;` first 220.
- A cast element pointer `((s32 *)(base + 0xC))[idx]`, `(s8 *)base + 0xC + idx * 4` and retyping the parameter as a
  byte pointer: 5 (identical code).
- The same arithmetic inline in the load (`*(s32 *)(base + 0xC + idx * 4)`): 255.
- The member's address staged in a local (`addr = (char *)&((Tbl *)base)->a[idx];`): 5. The load has to go through
  the member itself.
- The whole repair library from the saved best (`prove_chain.py --families all`, 400 of 424 children) found nothing.

What is controlled evidence and what is one function:

On the same game's 732 open functions with a saved source, 20 have a site the family rewrites. Of their children
(judged on the saved sources): 5 scored lower (1085 to 1080, 4005 to 3240, 6785 to 6450, 7255 to 5650, 21721 to 21291),
6 the same, 9 higher, among them a zero-offset site on a register-only near miss (25 to 35). Candidates to judge.

The rule is one function under old_agbcc. That a structure array member orders the address differently from pointer
arithmetic was also seen under KMC GCC 2.7.2 (decomp-repair `member_array_rows`, `record_row_member`), there for
record strides and an identifier index.
