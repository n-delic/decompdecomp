---
title: a collision search's u16 copies, its for loop's frame slot and an m2c parameter copy (KMC GCC 2.7.2, 2556 -> 0)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function looked like: a 228-instruction N64 collision search. It floors two float coordinates to `s16`
(`(f < 0.0f) ? (s16)(f - 0.99f) : (s16)f`), finds a quad-tree node, reads a byte count and expands a run list into a
`u16` stack array, then walks the list: each triangle's kind (`flags & 0xF`) skips 5 and 6 (one `sltiu` range test),
7 or 9 (`(t == 7) | (t == 9)` computed with `xori`/`sltiu`/`or`) and 8, calls a ray test that fills an address-taken
distance, and keeps the nearest hit (its point, a 3x3 matrix, the sub-index). Frame 0x108, s0-s7, fp and f20/f22 all
saved, three values spilled (a pointer parameter, the sub-index, the record row base).

The source change, and the measured result (the app's judge, `fast_judge` and `compile_and_diff`), from the saved best
2556 (an m2c draft with a search's fences):
- The run list read as `u16` elements (`((u16 *) sp58)[i]`; m2c's `M2C_UNK *` view stepped 8): 2556 -> 2406.
- The byte count `u8 n` retyped `u16` (the target masks it `andi 0xFFFF`; a `u8`'s 0xFFFF mask is folded to `0xFF`):
  2406 -> 2256 (decomp-repair rule `byte_local_halfword_mask_u16`).
- One typed record for the object parameter (index-first sums, the array offset added apart) and both floor
  conversions inline in the call's arguments, the node read first: 2256 -> 2171 -> 1929.
- The kind's `u16` copy assigned before the 5/6 range test, `t = kind; if (kind != 5 && kind != 6) { if (((t == 7) |
  (t == 9)) == 0 && kind != 8)`: its set and use are in different blocks, so combine keeps the copy (`addu $v1, $a0,
  $zero` in the branch's delay slot) and the `andi 0xFFFF` reads it: 1929 -> 1664 (rule
  `halfword_copy_before_range_test`). The same copy in the same block, or the kind itself `u16`, folds or loses the mask.
- The loop counter's start out of the search's triple `do { } while (0)` fence, set just above the loop guard: 1664 -> 1329.
- The distance read once, `((d = spA4) > -5.0f) && (d < best)` and `best = d;` (the target loads it once into `$f2`
  and copies it with `mov.s`): 1329 -> 1174.
- m2c's copy of the pointer parameter (`spB4 = arg3; ... *spB4 = ...`) dropped, the parameter written directly:
  1174 -> 637 (library `parameter_copy_drop`).
- The guarded `do { } while (i < n)` as `for (i = 0; i < n; i++)`, the masked guard copy gone: 637 -> 550. This is what
  sized the frame: the `for` gave 0x108 where every guarded do-while gave 0x100, with every spill at the target's offset
  (the 8 bytes sit after the last spill slot).
- The search's `do { copyMatrix3x3(..); } while (0);` fence dropped: 550 -> 0 (prove_chain's
  `explicit_loop_backedge` also reached 0, with a label scaffold instead).

Failed experiments that would otherwise be repeated: `static inline` helper for the 7/9 test (loses the `andi
0xFFFF`, 1579); the kind declared `u16` (3099); a pointer local for the node slot set at the top (2446); the loads kept
in temporaries with the conversions inline (2739); the dead frame slot chased through bestSub spellings and caller-save
theory before the `for` loop settled it.

What is controlled evidence and what is one function: one function; each step's score is measured alone and in the
chain above. The sibling function in the same unit (217 instructions) has the same copy, range test and dead slot, so
the two rules and the `for` loop are worth trying there first.
