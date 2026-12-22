---
title: a pointer-walk table search is an indexed for with break, and a slot-pointer swap is two indexed stores (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

An N64 actor-pool free routine, 50 instructions, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2` (the project's profile,
unchanged). It searches a global pointer table for the actor, swaps the found entry with the last one, decrements the
count and recurses on a child pointer at `+0x3C`. The saved best (m2c, 120) had three parameters, the search as a guarded
`for (;;)` walking a pointer beside the index (`if (x != *p) { i += 1; p += 1; if (i < n) continue; } break;`) and the swap
through a slot pointer (`t = &(&G)[k]; v = *t; (&G)[i] = v; *t = x;`). The only non-register row: the target loads the
bound straight into `$a0` (`lw $a0; blez $a0`) for the whole loop, ours loads it into `$v0` and copies it (`move $a0, $v0`).

The source change, and the measured result before and after (scores, the judge used):

The app's exact judge (`fast_judge.py`, then `compile_and_diff`):
- search as `for (i = 0; i < n; i++) { if (x == (&G)[i]) break; }` on the saved best: 120 -> 0 (with m2c's three-parameter
  prototype and its stray `freeActor(child, moved, &G)` arguments, which happen to keep `$a1`/`$a2`).
- the faithful source, the one parameter every matched caller passes: prototype alone 150, + the `for` 30 (only `$a1`/`$a2`
  exchanged between the table base and the moved entry), + the swap written `(&G)[i] = (&G)[k]; (&G)[k] = x;` (or with the
  moved value in a local, `v = (&G)[k]; (&G)[i] = v; (&G)[k] = x;`) 0. The slot pointer is a pseudo of its own that is
  allocated ahead of the base and the value.

decomp-repair #4074: rules `pointer_search_loop_index_for` and `slot_pointer_swap_inline` give both children (checked with
decomprepair 0.6.1123: 120 -> 0, and 30 -> 0). The own parameter list from the callers is repair request 1797901572-d627.

Failed experiments that would otherwise be repeated:

With the swap already fixed (one parameter): the pointer walk in m2c's `for (;;)` 120, the index in m2c's `for (;;)` 125,
`i = 0; if (i < n) { p = &G; do { if (x == *p) break; i++; p++; } while (i < n); }` 650, the same indexed 880,
`for (i = 0, p = &G; i < n; i++, p++)` 120. Keeping the slot pointer and only dropping the moved local (`(&G)[i] = *t;`) 30.
Neither the pinned library (v0.6.716, 662 children through prove_chain) nor a current build (0.6.1123, 237 `propose`
children) had a child better than 120 before #4074.

What is controlled evidence and what is one function:

One function. The loop-form and swap-form scores are controlled variants of one source (only the named block changed).
