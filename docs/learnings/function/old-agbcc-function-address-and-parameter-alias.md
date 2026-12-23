---
title: old agbcc function address and parameter alias
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

A 58-instruction GBA object initialiser (`old_agbcc -mthumb-interwork -O2`): four function pointers stored into the
object, a call, a branch on a byte, a one-bit field cleared, two more pointers stored. The target starts
`adds r4, r0, #0; adds r5, r4, #0` and uses `r5` only for `adds r1, r5, #0; adds r1, #0x90`.

The source change, and the measured result before and after (scores, the judge used):

The m2c draft scored 375 (app judge). Two edits, each worse alone, together byte-identical:

- m2c declares the functions `extern s32 sub_X;` and stored `= sub_X;`, which reads the function's first word.
  Written `= &sub_X;` (decomp-repair `code_label_address`): 1913 alone.
- A second name for the parameter, declared at the top and used for the one far access:
  `u8 *raw = (u8 *)self; ... *(void (**)(void))(raw + 0x90) = sub_X;` (`parameter_second_copy`): 900 alone.

decomp-repair `code_address_param_alias` (rule) writes both as one child (375 -> 0); `prove_chain.py --combine 10`
on those two families also reaches it.

Failed experiments that would otherwise be repeated:

The app's saved best (305) had one value read staged through a temporary: the extra `ldr` filled the place of the
missing `adds r5, r4, #0`, so the length matched and the score looked good while the program was wrong. From it the
rule gives 85 and `independent_statement_swap` then 0.

What is controlled evidence and what is one function:

One function. The scores are from the app's judge run standalone.
