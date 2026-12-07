---
title: A seed step at -O1: source order is instruction order, shift staged before the store, result in the dead operand
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O1
evidence: verified
date: 2026-12-05
---

What the function (or case) looked like and the exact compiler and flags:

A 19-instruction random-number step in an N64 game: two `u32` seed words, the second replaced by
`(a >> 16) | (b << 16)` and the first by `(((b >> 3) ^ b) >> 4 & 0xFFFF) | (a << 16)`, which is returned. The target
holds `&second` in `$a0` (load and store through one pointer), computes `sll $v0,$v0,16` of the old first word between
the `or` and the `sw` of the second word, and returns with `addu $v0,$a2,$zero`. Its instruction order is exactly a
naive source order: no first scheduler ran. The project's profile is `-O2`; the match is `-O1` (no `sched1`, no
`sched2`), applied as a per-function profile through a `compiler_experiments` trial and `suggest`.

The source change, and the measured result before and after (scores, the judge used):

Exact (fast_judge and the app's trial):

```c
s32 func(void) {
    u32 a, b, r, t, x;
    u32 *p;
    a = D_first;
    p = &D_second;
    b = *p;
    t = (a >> 16) | (b << 16);
    a <<= 16;
    *p = t;
    t = (((b >> 3) ^ b) >> 4 & 0xFFFF);
    b = t | a;
    D_first = b;
    return b;
}
```

Under `-O1`, from the plain form with the pointer (435), the four edits pointer-staging aside (store value staged in
`t`, `a <<= 16` between staging and store, the other half staged in the same `t`, the result written back into `b`)
are each no better alone (285, 420, 240, 225 for the partial combinations); all together 0. The return through
`move` is the result sharing `b`'s pseudo, which lives from the load and so cannot take `$v0` (it holds `a`).
decomp-repair `staged_shift_result_reuse` offers every subset, the full one first. From the 60 state (`a <<= 16`
after the store) `prove_chain` finds `store_run_move` -> 0.

Failed experiments that would otherwise be repeated:

- `-O2` (the project's profile): about 1,000 spellings over declaration order, temporaries, result variable, shift
  placement and operand order; best 225 (r in `$v0`, no `move`) or 95 only with four nested `do { } while (0)` fences
  (the saved best). sched1 sinks the second word's store whenever the result reuses `b`.
- `-O2 -g`, `-O2 -fno-expensive-optimizations`: no better. `-O2 -fno-schedule-insns` reaches 70 (sched2 still moves
  the shift).
- Static inline helpers for the step or the mix: 285 to 915.

What is controlled evidence and what is one function:

One function. The general lesson (a block whose order is a naive source order and whose saved best needs loop fences
to stop sched1 was likely built at `-O1`; judge the plain source there, not the fenced best) is a hypothesis from this
case; the app's `levels` line judged only the fenced best (`-O1` 545) and hid it.
