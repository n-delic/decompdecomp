---
title: A rotated shift loop with a cached count is a while that reads the count at each use (KMC GCC 2.7.2)
kind: function
compiler: KMC GCC 2.7.2 (gcc-2.7.2-kmc) -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 38-instruction N64 password checksum (KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2`, the function's own
profile): for each bit of a byte buffer, the bit's value is shifted right by a `u16` global count while anything is
left, and the results are summed. The target's inner loop uses plain branches and re-makes the masked count in the
loop branch's delay slot:

```
srlv  $v0, $v1, $t0
beqz  $v0, L2
move  $a1, $t1
andi  $v0, $a1, 0xffff
L1: srlv $v1, $v1, $v0
srlv  $v0, $v1, $v0
bnez  $v0, L1
andi  $v0, $a1, 0xffff
```

m2c wrote it as a guard, a local holding the count, and a rotated goto loop:

```c
if ((v >> (gCount & 0xFFFF)) != 0) {
    n = gCount & 0xFFFF;
loop_1:
    v = v >> n;
    n = gCount & 0xFFFF;
    if ((v >> n) != 0) { goto loop_1; }
}
```

which compiles to `beql`/`bnel` with the shifts rotated (saved best 770, every library family at or above it).

The source change, and the measured result before and after (scores, the judge used):

The loop the game had, with the count read where it is used:

```c
while ((v >> (gCount & 0xFFFF)) != 0) {
    v = v >> (gCount & 0xFFFF);
}
```

770 -> 0 on the saved best with its fences kept (fast_judge, the app's judge; the app then recorded the match).
GCC 2.7.2 copies the `while` test in front of the loop itself; the cached local is one pseudo live round the loop,
which is what turned the branches into branch-likely ones. The mask is the global's `u16` read, so `>> gCount` with
no mask scores the same. decomp-repair rule `rotated_shift_loop_count_inline` (RetroReversing/decomp-repair#4218)
makes this child from the goto form, the `do { } while` form clean_rewrite writes, and a bare identifier count.

Failed experiments that would otherwise be repeated:

- The count read in place but the goto loop kept: 1140.
- The `while` loop over the cached local: 1240.
- A from-scratch source with a `u16 n` local for the count in the inner loop (and a `u8 frame[8]` pad): 1267 (`u32 n`: 1242); the same source with the global read at each use: 2, and 0 without the pad.
- A pad array in the from-scratch source (`u8 frame[8]`) made the frame 16 where the target's 8 is the compiler's own;
  in the saved best's spelling (`s32` return, m2c's locals) its `__repair_frame[8]` is needed instead: the `while`
  form without it scores 360. Which locals take the compiler's own 8 bytes depends on the spelling; judge both.

What is controlled evidence and what is one function:

One function. The two halves (in-place count, `while`) were measured alone and together on the same seed; the rule's
child scored 0 from all four start forms the session printed (saved best 770, plain 785, clean_rewrite_structure 775,
clean_rewrite 790).
