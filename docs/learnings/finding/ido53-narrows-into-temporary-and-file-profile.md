---
title: ido-5.3 narrows an s16 into a temporary and moves it; a dead-epilogue unit needs the file's compiler
kind: finding
compiler: ido-5.3 -O2 -mips2 -G 0 (project default ido-7.1)
evidence: controlled
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

An N64 debug overlay drawer (199 instructions: an ortho matrix into a 64-byte frame buffer, then a `do { } while (i < 32)`
loop of four vertex calls per bit of a debug word) in a game whose project default is `ido-7.1 -O2 -mips2 -G 0
-non_shared -Xcpluscomm -Wab,-r4300_mul`. Its typed C judged 217 under ido-7.1: the frame 8 bytes too large and register
rows around every `s16` narrowing. The target narrows into a temporary and then moves it to the saved register
(`sll $t2, $s3, 16; sra $t3, $t2, 16; move $s3, $t3; move $a0, $t3`, the loop counter `sll $t1, $s7, 16; sra $t2, $t1,
16; slti $at, $t2, 32; sh $t2`); ido-7.1 narrows in place (`sll $s3, $s3, 16; sra $s3, $s3, 16`).

The source change, and the measured result before and after (scores, the judge used):

The same C under `ido-5.3` with the same flags: 217 -> 8, only stack rows left (fast_judge, then a compiler_experiments
trial). Then the frame: IDO -O2 gives every declared scalar a home in declaration order from the top, u8 locals sharing a
word, even when it lives in a register. The target had 12 bytes of homes above the buffer; the source declared more. The
single-assigned `s16 y` written as `((s16)(EXPR))` at its four reads and the declarations ordered `u8 r, g, b; s16 i;
s16 x; s32 bit; u8 buf[0x40];` gave 0 (8 -> 0).

The two functions after it in the same file end in a `while (1)` with IDO's 32-aligned dead epilogue. With the matched
C of every function from the file's 0 mod 32 start in front (`app/predecessor_units.py`'s `unit`), both were
byte-identical under ido-5.3 (a 43-instruction fault-message thread 100 -> 0, a 61-instruction boot thread 140 -> 0
after one dropped constant argument). Under the project's ido-7.1 the unit can never link exact: two of its
predecessors match only under ido-5.3 (a sync-message switch 20 under ido-7.1, the drawer 205).

Failed experiments that would otherwise be repeated:

Under ido-7.1 no spelling closed the narrowing rows: `s32 x, y` with or without `(s16)` casts, `x = ` inside the call's
argument, `for` for `do`/`while`, unused `s32` pads anywhere (an unread local gets no home). `-g3` (377) and `-mips1`
(731) are worse. Under ido-5.3, block-scoped declarations get homes above the function's own, so moving `bit` into the
loop body did not shrink the frame. Inlining `x` instead of `y`, or both, left 30-46 in register rows; only `y`
inlined is exact.

What is controlled evidence and what is one function:

Controlled: the same source under both compilers (217 vs 8, then 205 vs 0), and the predecessors judged one by one
under both. One file of one game: when an ido-7.1 project's function is stuck on register rows around `s16`/`u8`
narrowings, or a dead-epilogue unit will not link, judge the saved best under ido-5.3 and check which compiler its
matched neighbours were saved with; a file is one compiler.
