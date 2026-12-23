---
title: a const record parameter lets KMC -g load it above a store through another pointer
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: observation
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags: an N64 racing game's 95-instruction sound
start copies a record parameter into a new object, then, in two switch arms, writes `copy->type = 4; log(src->name);`.
The target has `lw $a0,0($s0); li $v0,4; jal; sw $v0,8($s1)`: the load of the parameter's field is scheduled above the
store to the other object.

The source change, and the measured result before and after (scores, the judge used): declaring the parameter
`const Blob *` gives that order (score 440 -> 0 on the app's judge; only nine reordered rows differed). Without
`const` the compiler emits `li; sw; lw a0; jal; nop` and fills the arms' branch delay slots with the `li`.

Failed experiments that would otherwise be repeated: putting both statements on one source line, and the arms as one
`case 5:` falling into `case 1:` through a goto (wrong register order), did not change the load order.

What is controlled evidence and what is one function: one function. The same draft also reached 0 without `const`
through the library, where the call's argument is staged in a local before the store.
