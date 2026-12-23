---
title: a ROM word filled into a buffer is read once before the loop (GBA old_agbcc)
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

A 46-instruction routine: three word globals cleared, a call that takes the two parameters unchanged, a 256-word
array inside the object filled with one word of cartridge ROM, a global copied from a member and bit 0 of a flag
byte cleared. old_agbcc -mthumb-interwork -O2.

The source change, and the measured result before and after (scores, the judge used):

From the m2c draft (705, the app's judge and fast_judge), three edits together give 0:

1. `C = B = A = 0;` as `A = 0; B = 0; C = 0;` (alone 300).
2. The second parameter declared and passed to the callee, which reads it: the zero then sits in r2, not r1.
3. In the backward-goto fill loop, `*p = *(s32 *)0x08......;` as a local read after the counter's clear and before
   the pointer's set, `*p = v;` (with 1 and 2: 285 or 280 -> 0).

A typed `for` over an array member reading an `extern const s32` also scores 0.

Failed experiments that would otherwise be repeated:

The value read before the counter's clear scores 60. A `for` loop with the plain cast (not const) in the body
scores 215, because the store may alias the address. Edits 2 and 3 without 1 score 470.

What is controlled evidence and what is one function:

One function. Edit 3 is decomp-repair rule `thumb_rom_fill_value_before_loop`, edit 1
`literal_store_triple_chain_split`, edit 2 the `arm_untouched_param_argument` family.
