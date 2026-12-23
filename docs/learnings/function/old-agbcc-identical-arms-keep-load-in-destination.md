---
title: two identical if/else arms keep a halfword load in its destination register (old agbcc)
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags: a 244-instruction Thumb function that
resolves a relocated pointer in place and then reads through it, `ldrh r5, [r5]` followed by `adds r5, r5, r0`.
`old_agbcc -mthumb-interwork -O2`.

The source change, and the measured result before and after (scores, the judge used): with
`p = (T *)(u32)*(u16 *)p; p = (T *)((u32)p + base);` the output is `ldrh r1, [r5]` then `adds r5, r1, r0`: combine
folds the zero-extending load into the add and reload loads into a scratch register (score 90 with the app's judge).
Writing the add in both arms of an `if` on any live value,
`if (obj) p = (T *)((u32)p + base); else p = (T *)((u32)p + base);`, gives `ldrh r5, [r5]` and score 0: the load
and the add are in different basic blocks while combine runs, and the later jump pass merges the arms and drops the
test, so no instruction is added. The program is unchanged.

Failed experiments that would otherwise be repeated: a ternary, `&&`, `do {} while (0)` around either statement,
an `if` with an empty arm, a goto to the next label, `volatile` on the halfword read, operand order and casts to
`s32` or `u8 *` either keep the scratch register or add a compare and branch.

What is controlled evidence and what is one function: one function. The pass explanation comes from the compiler's
RTL dumps (`-da`): the load still has the pointer as its destination after cse, and is gone into the add after
combine.
