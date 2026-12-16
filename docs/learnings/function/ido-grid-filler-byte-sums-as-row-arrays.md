---
title: IDO -O1: m2c byte sums with two scaled indices are a 2-D array (base + row first)
kind: function
compiler: ido-5.3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: observation
date: 2026-12-16
families: byte_sum_row_array_index
---

## What the function looked like and the exact compiler and flags

An 82-instruction grid filler in an N64 puzzle game (`ido-5.3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm
-Wab,-r4300_mul`, the function's own profile, unchanged). Two nested counted loops (`i < 24`, `j < 16`), two calls to
a random-number helper per cell, and four word accesses through one `u8 *` parameter, all locals on the stack (`-O1`).
The saved best (55) was m2c's byte sums:

```c
*((s32 *) (((j << 2) + (arg0 + (i << 6))) + 0xC00)) = (temp - (*((s32 *) ((j << 2) + (arg0 + (i << 6)))))) / 32;
...
*((s32 *) (((j << 2) + (arg0 + (i << 6))) + 0x1200)) = (temp - (*((s32 *) (((j << 2) + (arg0 + (i << 6))) + 0x600)))) / 32;
```

Every instruction was right; eleven register rows remained, all from one operand order: the target computes
`addu $t6, $t3(base), $t5(row)` then `addu $t0, $t6, $t9(col)`, ours `addu $t0, $t9(col), $t6`.

## The source change, and the measured result before and after

The offsets 0, 0x600, 0xC00 and 0x1200 are four `s32 [24][16]` arrays (0x600 bytes each) in one record; the matched
neighbour that fills the first two arrays spells its accesses as byte sums, and there the order happens to come out
right. Written as arrays, the function is exact (fast_judge 55 -> 0, then `compile_and_diff` byte-identical):

```c
((s32 (*)[16]) (arg0 + 0xC00))[i][j] = (temp - ((s32 (*)[16]) arg0)[i][j]) / 32;
...
((s32 (*)[16]) (arg0 + 0x1200))[i][j] = (temp - ((s32 (*)[16]) (arg0 + 0x600))[i][j]) / 32;
```

A record of four arrays on a typed parameter (`arg0->c[i][j] = (temp - arg0->a[i][j]) / 32;`, the source the app
keeps) and the same record through a cast of the `u8 *` parameter are exact as well: what matters is that IDO builds
the address from the indexed form, `(base + row * 64) + col * 4`, with the base and the row first.

## Failed experiments that would otherwise be repeated

- A grid of four associations of the byte sum at each of the four sites (256 candidates: `(j << 2) + (p + (i << 6))`,
  `(p + (i << 6)) + (j << 2)`, `p + ((i << 6) + (j << 2))`, `(p + (j << 2)) + (i << 6)`): the saved best's spelling
  stayed best at 55; `p + (i << 6) + (j << 2)` at every site scored 595. No association of the byte sum gives the
  array's tree.
- `prove_chain.py --list` on the saved best: 60 families produce children, none writes a second subscript.

## Permuter gap fixed

decomp-repair `byte_sum_row_array_index` (Rust only, declares `REPAIR_META`, lanes draft/beam/local): a dereference
of a byte pointer (`u8`/`s8`/`char *`, or `void *` cast to `u8 *`) whose sum is an optional offset plus exactly two
scaled index terms (`x << k` or `x * n` on a name), the smaller stride the element size and the larger a multiple of
it, becomes `((T (*)[cols]) (p + K))[row][col]`; each site alone and all of them together (this function needed all
four at once).

## What is controlled evidence and what is one function

One function. The array form being exact where every byte-sum association missed is measured on it with the app's
judge; that the indexed form's address order holds for other IDO `-O1` functions is a hypothesis.
