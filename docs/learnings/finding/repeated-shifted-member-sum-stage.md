---
title: a shifted sum that reads a record member, repeated across display-list stores, is staged once in a local
kind: finding
compiler: SN64 GCC 2.7.2 (sn-n64-272-0001), -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: controlled
date: 2026-12-13
---

What the function (or case) looked like and the exact compiler and flags: a 1071-instruction text-box renderer of an N64
game draws each 16-row strip of a box as a quad and then moves its four vertices on screen with `gSPModifyVertex`
(`0xB218000n`). The words are `((x + 0xA0) << 18) + sy` and `((x + box[i].pitch + 0xA0) << 18) + sy`, the second one
twice per arm. The target loads `pitch` (`lh`), adds `x`, `0xA0` and shifts by 18 once per arm, after the vertices, and
adds that one register into both words.

The source change, and the measured result before and after (scores, the judge used): written inline, the stores of the
display-list commands between the two uses go through pointers that may alias the record, so CSE drops the sum and cc1
loads `pitch` and shifts again (`lh`, `addu`, `addiu`, `sll` twice more per arm). Staging the sum in a block local,
`sx1 = (x + D_801E0020[i].pitch + 0xA0) << 18;`, with `sx1 + sy0` and `sx1 + sy1` in the two words: 30953 -> 26012 with
the local set one statement above its first use, 27617 when it is set at the first use (fast_judge, the project's
judge). The reg-normalised instruction multiset distance fell from 39 to 16, so the allocation of the rest of the arm
followed. decomp-repair `repeated_shifted_sum_stage` offers it: every repeated `((sum) << k)` whose sum reads a member or
an element, set at its first use and one and two statements earlier, while nothing the sum reads is assigned there.

Failed experiments that would otherwise be repeated: staging the y half as well (`sy0 = (0x78 - yy) << 2`) changed nothing
alone (30953). The existing families did not reach it: across 6129 children of that source none stages the sum
(`repeated_narrow_shift_stage` takes only `(v << k)` of one narrow local; `dead_local_stage` stages one whole statement).

What is controlled evidence and what is one function: one open function, the edit applied alone to one source and
measured against the unchanged source; the family's unit tests cover the shape, the operand and member checks and the
placements.
