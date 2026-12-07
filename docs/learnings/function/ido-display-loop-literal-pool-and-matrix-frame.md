---
title: An IDO display loop: rodata float globals as literals and matrix locals sized by their spXX gaps
kind: function
compiler: IDO 7.1 -O2 -mips2 -G 0
evidence: verified
date: 2026-12-07
---

What the function (or case) looked like and the exact compiler and flags:

A 133-instruction N64 setup-then-endless-loop function (IDO 7.1 `-O2 -mips2 -G 0 -non_shared -Xcpluscomm
-Wab,-r4300_mul`): three 4x4 float matrices on the stack passed by address to matrix helpers, a three-float vector,
and a loop that steps an angle by a constant and wraps it between -pi and pi. The saved best (37) read seven
`extern f32 D_8034xxxx` rodata words and kept four of them in `temp_fs*` locals before the loop; the matrices were
`f32 spB0;` scalars passed as `&spB0`. Frame 0x140 against the target's 0x130, two float registers swapped.

The source change, and the measured result before and after (scores, the judge used):

1. The rodata words are IDO's float literal pool (`read_data` decodes -1.56, -404.45, 20.19, -pi, pi, 2pi/100, 2pi):
   written as literals (`0.06283186f`, `3.1415927f`, ...) and the `temp_fs*` copies dropped, IDO hoists the loop's
   literals into the same callee-saved float registers itself and gives the declared locals no frame slots.
   37 -> 7 (fast_judge; decomp-repair `float_literal_global` alone reaches it).
2. The scalars sized by the gaps between their m2c `spXX` names, as `f32` arrays: `f32 sp120[4]; f32 spF0[12];
   f32 spB0[16]; f32 sp70[16];` (first declared highest). `sp120` reads three elements but is four long: with
   `[3]` IDO puts the padding word below it and every local below shifts by 4. 7 -> 0, app judge byte-identical
   under the function's own profile.

decomp-repair `sp_offset_scalar_to_array` had the idea but skipped this shape: it ignored a neighbour already
declared as an array (the scalar under `sp120[3]` took 64 bytes instead of 48), turned `f32` matrices into `s32`,
and could not grow the top array. `loop_float_literal_inline` never saw m2c's endless `loop_1: ... goto loop_1;`
(it knew only `label: if (...)` loops and real loops) nor a negative literal. Both fixed in one decomp-repair change;
the chain `float_literal_global` -> `sp_offset_scalar_to_array` (grown top array) -> `loop_float_literal_inline`
now reaches 0 from the saved best (fast_judge).

Failed experiments that would otherwise be repeated:

Declaration orders of the four `temp_fs*` locals, or declaring them in an inner block, never moved the frame or
the f24/f28 swap: the locals themselves were the difference (each costs a slot, and IDO's own hoisted literals
are allocated in another order).

What is controlled evidence and what is one function:

One function, verified by the app's judge. The literal-pool step is the general rule `float_literal_global`
already encodes; the array sizing is controlled by the library test added with the fix.
