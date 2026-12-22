---
title: a pointer sum's term that the target adds first is an integer sum with that term written first (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

An N64 racing game's save-block search, 82 instructions, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2` (the project's
profile, unchanged). Two nested loops walk a byte bitmap of allocated 32-byte blocks (`i < 0x8C`, `j < 8`), and the first
block of a run is returned as `*out = base + j * 0x20 + (i << 8)`, `base` a byte pointer into the save buffers. The saved
best was at 510.

The source change, and the measured result before and after (scores, the judge used):

1. The counters `i` and `j` `s32` -> `u32` (the target's `sltiu` loop tests) and the `found` flag `s32` -> `u8` (its
   `andi $v0, $t9, 0xff` before the outer `bnez`): 510 -> 5. The pinned library takes these by itself
   (`sltiu_loop_counter_unsigned` 510 -> 110, `constant_local_narrow` 110 -> 5).
2. The one row left was `addu $v0, $t5, $t1` against ours `addu $v0, $t1, $t5`: `$t5` is `i << 8`, `$t1` the loop's
   strength-reduced `base + j * 0x20` (started from the hoisted `base` in `$t8`). Written as an integer sum with the row
   offset first, `*arg1 = (void *)((i << 8) + (s32)(base + (j * 0x20)));`: 5 -> 0 (fast_judge, then the app's
   `compile_and_diff`: matched, linked bytes identical).

decomp-repair rule `pointer_sum_integer_term_first` (#4179) offers step 2 from the pointer sum; its child is the match.

Failed experiments that would otherwise be repeated:

Every pointer-arithmetic spelling scored 5 (the pointer stays first in the `addu`): `(i << 8) + (base + (j * 0x20))`,
`(base + (j * 0x20)) + (i << 8)`, `(i << 8) + &base[j * 0x20]`, `(base + (j << 5)) + (i << 8)`, `base + (j * 0x20) + (i *
256)`, and the integer form with the pointer first, `(s32)base + (j * 0x20) + (i << 8)` or `(u32)(base + (j * 0x20)) +
(i << 8)`. Worse: `base + (i << 8) + (j * 0x20)` and `base + (i * 0x100) + ..` (837, the giv takes the other term),
`&base[(i << 8) + (j * 0x20)]` (1017), `base + idx * 0x20` with `idx = i * 8 + j` (1467), the symbol inline instead of
`base` (837, 1192). prove_chain on the 5 judged all 283 children of the pinned library with no improvement.

What is controlled evidence and what is one function:

One function. The operand-order claim (a pointer sum keeps the pointer operand first in GCC 2.7.2's `addu`, an integer
sum keeps the written order) is a hypothesis from the eight invariant spellings, not read in the compiler's source.
