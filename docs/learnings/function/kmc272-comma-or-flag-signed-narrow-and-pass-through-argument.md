---
title: An assigned || flag in a signed narrow local, and a pass-through argument register (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 53-instruction N64 quadtree node climber (gcc-2.7.2-kmc `-G0 -mips3 -mgp32 -mfp32 -O2`, the function's own profile).
It walks up from a node while the point (x, z) lies outside its bounds. A parent of -1 calls a hook with the fifth
argument and returns NULL; otherwise it calls the quadtree's descend routine. Target signs:
- the out-of-bounds test is a value: `move $t0, $zero` in the first test's slot, `addiu $t0, $zero, 1` in the slots of
  `bnel`/`beql`, then `addu $v0, $t0, $zero` on both paths into the join, and the test is on `$v0`;
- `$a3` is never written: the caller's fourth argument goes straight on to the callee, whose matched C takes four;
- no hoisting: each iteration re-extends `x` and `z` (`sll; sra`) and re-materialises -1.

The source change, and the measured result before and after (scores, the judge used):

Isolated judge (`fast_judge.py`, the app's judge-worker), then the app (`compile_and_diff`: byte-identical).

The saved best (791) was m2c's: `if ((A) || (B) || (C) || (v = 0, (D))) { v = 1; }`, with `v` also used before the
loop as a cached `(u32)` cursor to field +6 (stale once the loop moves the node). It also had a phantom `f32` third
parameter and called the callee with three arguments.

| edit | alone | together |
|---|---|---|
| fold `if (... \|\| (v = 0, D)) { v = 1; }` into `v = A \|\| B \|\| C \|\| D;` | 791 -> 315 | |
| read field +6 from the node, not the cached cursor | 1076 | 316 after the fold |
| flag `s32` -> `s16` (needs the cursor gone) | | 315 -> 11 |
| parameters `(void *, s16, s16, s16 *quadrantOut, s32)`, `quadtreeDescend(.., quadrantOut)` | 780 | 11 -> 0 |

Widths of the flag on the folded state: `s16` 0, `s8` 0, `u8` 400, `u16` 400, `s32` 305. Only a signed narrow local
gives the join copy. The written-out version that matched: `s16 outside; ... loop: outside = x >= n->maxX ||
x < n->minX || z >= n->maxZ || z < n->minZ; if (outside) { ...; goto loop; } return quadtreeDescend(n, x, z, q);`
on a typed node record.

Library: decomp-repair #4221 (`comma_flag_or_chain_assign`, `or_flag_local_narrow`). Repair list 1797920655-9b10 for
the pass-through argument.

Failed experiments that would otherwise be repeated:

- A `for (;;)` with `break` (1820): loop.c hoists the `sll/sra` extensions and the -1 out of the loop. The target is a
  `goto` loop.
- A `static inline` helper returning the `||`, an explicit second local `t = A || ..; outside = t;`, and `? 1 : 0`: all
  305 (cse folds the copy for a word local).
- `u8`/`u16` flag: 400.

What is controlled evidence and what is one function:

One function. The width table (s8/s16 exact, unsigned and word not) is controlled on that one source. Why a signed
narrow local keeps the copy is a hypothesis (the sign extension of the 0/1 value as a separate insn that combine
reduces to a move after allocation); it was not checked in the compiler source.
