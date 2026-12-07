---
title: ido71 frame relay and address fold together
kind: function
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: observation
date: 2026-12-07
---

What the function (or case) looked like and the exact compiler and flags:

An N64 IDO 7.1 function (67 instructions, three calls, a `u8` result kept in a frame byte) whose only difference was
the frame size: `addiu $sp,$sp,-0x48` where the target has `-0x40`, every spill offset shifted by 8. The m2c draft had
five locals: a relay (`temp_a1 = arg0 + 0xC; sp30 = temp_a1;`), an address local (`temp_s1 = arg0 + 0x88;` read four
times), the `u8` result, and a float product.

The source change, and the measured result before and after (scores, the judge used):

Fold the relay into `sp30` (`sp30 = arg0 + 0xC;`, its uses read `sp30`), write `(arg0 + 0x88)` at each use of
`temp_s1`, and declare the `u8` result before `sp30`. App judge: 6 -> 3 (both folds) -> 0 (declaration swap).
`frame_copy_local_fold` (decomp-repair PR #2734) now proposes the combined fold first, with its declaration orders.

Failed experiments that would otherwise be repeated:

Each fold alone is worse than the start: relay only 11, address only 8, so a chain that keeps only improving steps
never takes either. Inlining the float product too: 10-16. Every order of the remaining locals other than result
first: 3. ido-5.3 with the same flags: the same 6.

What is controlled evidence and what is one function:

One function; the scores are the app's judge. The rule that every declared IDO local costs a frame slot is shared
with the family's earlier cases.
