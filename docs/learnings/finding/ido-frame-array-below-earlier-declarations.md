---
title: IDO lays an array below every local declared before it, register scalars included
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: controlled
date: 2026-12-07
---

What the function (or case) looked like and the exact compiler and flags:

A 75-instruction proximity test in a C++ N64 game built with IDO 7.1 NCC (flags above): a loop over a `u8`-counted
pointer table calls a matrix helper with a 0x44-byte stack buffer, then a distance helper on it, and spawns an
object when nothing is within range. Frame 0xA0, saved registers up to 0x40, the buffer at `0x54($sp)`. m2c (and the
saved best, score 1) declared the buffer first, `s32 sp54[17];`, and it landed at 0x5C: one `addiu $s2, $sp, ...` row.

The source change, and the measured result before and after (scores, the app's judge):

Declaring any two of the scalar locals (`s32 var_s0; u8 var_v1;`, or any other pair of the five) before the array
moved it down to 0x54: 1 -> 0, all 20 ordered pairs. Those scalars all live in registers; their declarations still
take room above the array. A matched sibling of the same class had arrived at the same layout with a symbol-address
pointer local (`__base_D_... = &D_...;`) declared second; that works too but is not needed.

Failed experiments that would otherwise be repeated:

Changing the array's size (`[16]`, `[19]`, `char [0x4C]`, `double [9]`): the frame grows or shrinks with it and the
array stays at the frame's top. Moving one scalar above it, or declaring an unused scalar above it: no change.
Retyping the `u8` count local to `s32` moves the array (the `u8` local was what took the room) but swaps `$v1` for
`$v0` (25). Scoping the array inside the loop: no change. IDO 5.3 with the same flags: same scores.

What is controlled evidence and what is one function:

The 20-order sweep is controlled on this one function. That IDO allocates frame room in declaration order is the
project's standing rule; that it does so for register-allocated scalars only once two of them precede an array is
measured here, not read in IDO (no source). decomp-repair `array_declaration_depth` moves an array declaration among
the others, one position per child.
