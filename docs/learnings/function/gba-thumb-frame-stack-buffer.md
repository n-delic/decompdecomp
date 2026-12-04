---
title: a GBA Thumb function whose frame is one stack buffer m2c declared as a word
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-04
---

What the function (or case) looked like and the exact compiler and flags: a 22-instruction Thumb function of a GBA
game (`old_agbcc -mthumb-interwork -O2`) that copies a table into a stack buffer with one call and the buffer into
RAM with a second. The machine draft had `M2C_UNK sp0;` and passed `&sp0` to both calls.

The source change, and the measured result before and after (scores, the judge used): the saved best scored 2 (the
two rows `sub sp, #4` / `add sp, #4` against the target's `add sp, #-0x15C` / `add sp, #0x15C`). `u8 sp0[0x15C];` is
byte-identical in the app's judge (0). 0x15C is both the frame the prologue reserves and the length both calls pass.
The m2c drafts and the automatic repair trials had not closed it: the stack-extent families read MIPS
`addiu $sp` frames, and `stack_local_size_adjust` only offers 15 to 17 words. decomp-repair `arm_frame_stack_object`
reads the ARM/Thumb prologue (also `ldr rX, =0xFFFFFnnn; add sp, rX`) and the call lengths, and writes this child.

Failed experiments that would otherwise be repeated: none needed; no other edit was tried.

What is controlled evidence and what is one function: one verified match. The family was then run (isolated judge,
nothing submitted) on the saved sources of that game's open functions under 450 instructions: 20 got children and
12 scored better, among them `s16 sp0;` -> `s16 sp0[2];` (925 -> 365 and 920 -> 510), 6302 -> 4730 and
5947 -> 5417; 8 did not improve (some got much worse: the object is not always the whole frame). None of those 12
was taken to a match.
