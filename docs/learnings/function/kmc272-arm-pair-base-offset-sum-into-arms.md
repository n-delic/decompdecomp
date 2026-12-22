---
title: A pointer chosen per arm is one sum in each arm, not m2c's base/offset pair summed at the join (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: controlled
date: 2026-12-22
families: arm_pair_sum_fold
---

What the function (or case) looked like and the exact compiler and flags:

A 49-instruction N64 menu drawer (KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2`, the project's own profile). After a
flag test, each arm loads one table's address and the page index scaled by the table's row size, and both arms meet at
a single `addu $a1, $v1, $v0` at the join: in the first arm `$v1` is the table and `$v0` the offset, in the second the
other way round. m2c reads that as two locals set in both arms and summed at the call:

```c
if (D_800E2456 != 0) { var_v1 = &gMenuPagePrimaryEntries; var_v0 = gMenuPage * 0x10; }
else                 { var_v1 = (? *) (gMenuPage * 0xC); var_v0 = (s32) &D_800B30DC; }
drawMenuLists(var_a0, var_v1 + var_v0, ...);
```

Compiled as written, the sum happens once after the join in registers the arms share, so the copies and the `addu`
land elsewhere (register rows, one missing and one extra `addu`).

The source change, and the measured result before and after (scores, the judge used):

Write the pointer once per arm, the sum inside the arm (the matched neighbours `drawMenuPageEntries` and friends pass
`(gMenuPage * K) + D_...` the same way):

```c
if (D_800E2456 != 0) { entries = gMenuPagePrimaryEntries + gMenuPage * 0x10; }
else                 { entries = D_800B30DC + gMenuPage * 0xC; }
drawMenuLists(rowY, entries, ...);
```

Each arm's `addu` is then the same instruction after allocation (commutative operands), and the final jump pass
cross-jumps them into the one `addu` at the join that the target has. The app's judge: saved best 235 -> 0; m2c draft
720 -> 0. Either operand order in either arm is exact. The fold alone is enough: the saved best's stray
`drawCursorNumber(arg0)` argument can stay (dropping only that argument was worse, 505).

decomp-repair rule `arm_pair_sum_fold` (RetroReversing/decomp-repair#4127) writes the fold from m2c's draft, as
`p = (cast)(a) + (b);` in each arm when the use was `(cast)p + q`.

Failed experiments that would otherwise be repeated:

Earlier agents spent 29 attempts on the split form (fences, a staged `temp`, shared ternaries, branch-local call
arguments) and stayed at 235; the library's other families (93 children on the saved best, 71 on the draft) reach 235
and 700 at best.

What is controlled evidence and what is one function:

Controlled: the same draft, only the fold changed, 720 -> 0 under the function's own profile; the fold on the saved best
alone, 235 -> 0. One function: that GCC cross-jumps the arms' sums is read from the target's shape, not from a pass dump.
