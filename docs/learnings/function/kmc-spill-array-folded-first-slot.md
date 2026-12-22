---
title: A float scratch array whose first slot m2c folded into its add is three slot stores (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
families: spill_array_folded_first_slot
---

What the function (or case) looked like and the exact compiler and flags:

A 121-instruction N64 car physics step (KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2`), twice the same block: a velocity
scaled by a time step into three frame slots (`mul.s; swc1 $ft0, 0x10($sp)`, then 0x14, 0x18), then added to the
position component by component. The first add reads the first product from its register (`add.s $fv0, $fv0, $ft0`), the
other two reload their slots. m2c saw no load of the first slot, so it folded that product into the add
(`x = (f32) ((A * k) + x);`), dropped its store, and named the array after the first slot it did see (`f32 sp14[3]`),
indexing the 0x14 and 0x18 slots as `sp14[0]` and `sp14[1]`. The diff: the `swc1 ..., 0x10($sp)` missing and every
other slot 4 bytes off, in both blocks.

The source change, and the measured result before and after (scores, the judge used):

Each block written as the source had it: `a[0] = A * k; a[1] = B * k; a[2] = C * k;` then `x = x + a[0];`,
`y = y + a[1];`, `z = z + a[2];` (m2c's temporary between a product and its slot may stay). App judge: saved best (the m2c
draft) 310; the first block alone 157, the second alone 153, both 0. The store into memory is why the first add keeps its
register: the array lives in the frame, the first add follows its store directly, and the other two are reloaded after a
store through the object pointer that may alias the frame (hypothesis, not read in the compiler source). decomp-repair
rule `spill_array_folded_first_slot` (#4133) proposes both blocks as one child from the m2c draft.

Failed experiments that would otherwise be repeated:

Earlier agents chased the tail instead (a float zero local, 832; the 400-scale stores through temporaries; the conjunct
mirror; 710): the tail was right as m2c wrote it. With the arrays fixed, the m2c `goto block_10` join, an `if`/`else`
with `F(0x3C) = F(0x34) = 0.0f;`, and a zero local all judge 0; a plain `F(0x34) = 0.0f; F(0x3C) = 0.0f;` after an early
`return` gives `sw $zero` twice (710).

What is controlled evidence and what is one function:

One function, two blocks of the same shape; the edit list is measured with the app's judge (`fast_judge.py`), and the
match confirmed by `compile_and_diff`.
