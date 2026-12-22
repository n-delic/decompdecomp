---
title: A row pointer local only read through is const: its load goes above the saves (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

An 86-instruction N64 per-frame helper (gcc-2.7.2-kmc `-G0 -mips3 -mgp32 -mfp32 -O2`, the project's own profile). It
picks a 6-byte row of a halfword table by a global index (`D + idx * 6`), steps a `u16` cursor global, resets it when
`row[cursor] == -1`, then loops `row[cursor]` times calling two helpers. The target computes the row address, steps the
cursor and does the `lh $a0, 0x0($v0)` of `row[cursor]` *before* `addiu $sp` and the saves (`sdc1 $f20` first, then
`$ra`, `$s2`..`$s0`). Everything after the prologue already matched in the saved best (820).

The source change, and the measured result before and after (scores, the judge used):

The app's judge, standalone (`fast_judge.py`), and the match recorded by `compile_and_diff`:
- saved best, `s16 *base = (s16 *)(D_800D8510 + D_800F85AA * 6);`: 820 (the cursor load hoisted early, registers
  rotated, and the saves above the arithmetic).
- `symbol_address_local` (decomp-repair; the table's address held in a local first, `s8 *tab = D_800D8510;
  base = (s16 *)(tab + D_800F85AA * 6);`): 360. Every instruction now right; only the 12 prologue rows reordered.
- that, with `const s16 *base;` (the declaration alone; the cast may stay `(s16 *)`): 0, the recorded match.
- `const s16 *base;` on the saved best without the address local: 510.

Why, read in the GCC 2.7.2 source: the load through `base` is an INDIRECT_REF, and expr.c sets its
`RTX_UNCHANGING_P` from `TREE_READONLY`, which a `const T *` gives. sched.c's `true_dependence` returns 0 for an
unchanging read after a store that is not unchanging, so the load no longer depends on the register saves (`$sp`
counts as a varying address, so the `MEM_IN_STRUCT_P` escape never applies to them) and sched2 puts the load and the
arithmetic feeding it above the frame setup. The same rule as docs/learnings/finding/entry-guard-const-read.md (a
parameter's read there); here the pointer is a local of the body, which the library's `const_read` family never makes
`const`. Now the JSON rule `const_read_local_pointer` (decomp-repair #4223) offers it, gated on a target load through
a non-`$sp` register before a callee-saved register's save.

Failed experiments that would otherwise be repeated:

- The table as a 2-D array, `extern s16 D_800D8510[][3];` read as `D_800D8510[D_800F85AA][(s16) t]` (hoping
  `MEM_IN_STRUCT_P` would free the load): 720. The `$sp` saves are varying addresses, so the struct escape can't apply.
- `const s16 D_800D8510[][3]` (a const array): 215.
- Earlier agents' notes: `char` vs `s8` for the table, pointer arithmetic for the base, dropping the temp, `(void)0`
  padding: 820 or worse.

What is controlled evidence and what is one function:

One function. The compiler rule is read in the source and agrees with the earlier finding's parameter case; the
`symbol_address_local` step (820 -> 360) is needed first here, and `const` alone on the saved best is 510.
