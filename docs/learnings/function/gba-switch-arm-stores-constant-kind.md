---
title: GBA switch arms with the common store written per arm
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: observation
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

An 84-instruction GBA setup function: callback stores, a three-arm `switch` picking a constant, a flag clear and calls.
old_agbcc -mthumb-interwork -O2.

The source change, and the measured result before and after (scores, the judge used):

The flag clear after the `switch` written in every arm, the default included (210 -> 0, app judge): the default arm then
derives the flag's address from the last pointer stored through (`subs r1, #0x6B`). decomp-repair rule
`arm_statement_after_switch_into_arms` (RetroReversing/decomp-repair#5065). The constant local typed `s16`, and a byte
read into a `u8` local before storing through a reloaded member pointer, were needed too.

A sibling 74-instruction function matched with the same shape once the constant local was `s16` (220 -> 0, found by
`constant_local_narrow`).

Failed experiments that would otherwise be repeated:

`s32` or `u8` for the constant local (480).

What is controlled evidence and what is one function:

Two functions for the `s16` local; one for the per-arm store.
