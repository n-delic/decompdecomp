---
title: An earlier direct read written through the local lifts its allocation priority
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-07
---

What the function (or case) looked like and the exact compiler and flags: a 243-instruction N64 score screen
(`gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g`) that writes a text label's buffer pointer into numbers in two loops.
The source read `writeDecimalInt(G.buf, n, 1);` once, then `buf = G.buf;` and used `buf` in both loops and after them.
Every instruction matched; the only rows were `$s6`/`$s7` swapped between `buf` and the second loop's strength-reduced
x-coordinate counter (score 45, 9 register rows).

Why: global.c colours pseudos by `floor_log2(refs) * refs / live`. `buf` had 7 references over 103 insns (0.136), the
counter 7 over 55 (0.255), so the counter took `$s6` first. Writing the earlier read through the local,
`buf = G.buf; writeDecimalInt(buf, n, 1);` (the later `buf = G.buf;` stays: the call may change the field), adds a set
and a use that flow counts before combine folds the copy back into `$a0 = G.buf` (combine never takes the references
back), so the instructions are unchanged and `buf` reaches 9 references (0.26) and is coloured first.

The source change, and the measured result before and after (scores, the project judge): that one statement, 45 -> 0
(the app recorded the match). decomp-repair family `early_read_local_load` proposes it.

Failed experiments that would otherwise be repeated: declaration order and `buf` placement (invariant, 45); a second
local copied from `buf` before the second loop (145-150, an extra move); duplicating the call into both arms of the
loop's `if`/`else` (fixes the swap but the arm's load then sits in the call's block and the scheduler puts `$a2` before
`$a1`, 180-230); `do { } while (0)` around the first loop to raise its loop depth (1420+); separate counters for the
two loops (140); a user `y` for the x coordinate (360+). `prove_chain --families all --combine 10` judged 1,147
children of the other families without moving 45.

What is controlled evidence and what is one function: one function, measured with the app's judge; the mechanism
(refs counted before combine) is read from flow.c/combine.c/global.c of the pinned compiler's source.
