---
title: under KMC GCC -O2 -g, a stored float field is read back with `lwc1` for the next product
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: observation
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:
a 166-instruction object initialiser that divides `1.0f` by a radius, stores the quotient in a field and then squares
it. The target has `swc1 $f0, 0x2c($s0); lwc1 $f0, 0x2c($s0); mul.s $f0, $f0, $f0`: the square reads the field back.

The source change, and the measured result before and after (the app's judge): a draft that kept the quotient in a
local scored 880 under the flags above (the profile the matched neighbours use; 1970 without `-g`). Reading the field
for the square, on a typed record (`r->inv = 1.0f / radius; ... r->invSq = r->inv * r->inv;`), reached 0.
`prove_chain.py --families all` does the same from the saved source in two steps (`stored_field_reread` 590, then
`expanded_field_record_view` 0), so no new repair is needed.

Failed experiments that would otherwise be repeated: none of the same source matched without `-g`.

What is controlled evidence and what is one function: one function.
