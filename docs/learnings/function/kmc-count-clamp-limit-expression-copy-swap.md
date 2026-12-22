---
title: A count clamp against a limit expression, m2c's loop counter as the result (cse copy swap)
kind: function
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 79-instruction controller-pak menu setup on an N64 game, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`. A loop over
16 file entries appends indices to a list, then the tail clamps the list's halfword count against a word limit plus
two and stores it: `lh $a0` (count), `lw $a1` (limit), `addiu $v0, $a1, 2`, `slt $v0, $v0, $a0`, `beqz` with
`addu $v1, $a0, $zero` in its slot, `addu $v1, $a1, $zero`, `slt $v0, $a0, $v1`, `bnel` with `addu $v1, $a0, $zero`,
`sh $v1`. m2c wrote the clamp with the dead loop counter as its result and the global re-read:
`i = G; if (G > L + 2) { i = L; if (G < i) i = G; } D = i;`. This is the sibling of
finding/cse-swaps-a-clamp-copy-into-the-load.md, with the count on the left of a limit expression.

The source change, and the measured result before and after (scores, the judge used):

1. The loop's byte offset written off the counter, `*(s32 *)(D + (i << 5))` (decomp-repair `counter_derived_offset`):
   100 -> 40. Left: the clamp's registers.
2. The count in `i`, a fresh result `n`: `i = G; n = i; if (i > L + 2) { n = L; if (i < n) n = i; } D = n;`: 40 -> 20.
   Left: the count's load lands in `n` (cse.c swaps `(set n i)` after `(set i mem)` because `n` outlives `i`).
3. A copy cse does not see as a register copy, `n = (s16)i;` (a sign_extend of a subreg; combine later folds it to a
   move because `i` already has 17 sign bits): 20 -> 0, the app's `compile_and_diff` byte-identical. The compare-flag
   form of the sibling finding (`cmpFlag = c > L + 2; r = c; if (cmpFlag) ...`, a fresh copy or `i`) is 0 as well.

decomp-repair PR #4056 adds a third site to `clamp_copy_after_compare_flag` for this form (flag and fresh copy): its
child of the 40 source judges 0; of the saved best 100 -> 60, then `counter_derived_offset` 0.

Failed experiments that would otherwise be repeated:

- A fresh result with `i` left as the loop counter and the global re-read (`n = G; if (G > L + 2) ...`), or a fresh
  `s16`/`s32` count local: 50 in every spelling (24 combinations of count, limit and clamp forms).
- The offset as `i * 0x20`: 906; only the shift form gave 40.
- `else n = i;` arms (with or without a limit local), an inverted test: 925-930 (the else block moves out of line and
  the inner `bnel` becomes `beqz; nop`).
- `n = (s16)i` also on the inner copy: 500. A `s16 n`: 635.
- Hoping cse's skip-blocks path keeps `n` inside one block (two ifs with single-use labels, `n = i; if (..) n = L;
  if (i < n) n = i;`): 30. Each not-taken rescan of the path stops at the first label, so `n` still lives past the
  block and still becomes the canonical register.
- decomprepair 0.6.1123 `propose` (372 families) on the 40 and 20 sources: no improving child; `prove_chain.py
  --families all --max-judged 0` on both: nothing below 40 and 20.

What is controlled evidence and what is one function:

One function, with each step measured alone from the one before. The cse rule and the rescan behaviour
(`cse_end_of_basic_block`) are read from the shipped gcc-2.7.2-kmc source. The narrow-cast copy is a second way to
avoid the swap, and it reads as plainer C than the flag, but it depends on the count already being sign-extended
from the cast's width.
