---
title: A guarded byte-stride pointer walk is an indexed for loop (SN 2.8.1)
kind: function
compiler: sn-n64-281 -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: observation
date: 2026-12-14
---

What the function (or case) looked like and the exact compiler and flags:

A 44-instruction N64 leaf-caller (an SN 2.8.1 game) that calls a checker on each word of a global table, counted by
a global `u32` bound, and on the first non-zero result calls two helpers and returns -1. m2c (and the search after
it) wrote it as a guarded `char *` cursor stepped by 4 and read as `*(s32 *)p`, beside a separate counter, inside a
`for (;;) { ... if (i >= (u32) N) goto block_5; continue; break; }` with `do { } while (0)` fences. Target clues: the
counter's `move $s1,$zero` sits before the guard's `beqz`; the table address (`lui; addiu $s2`) is built after the
loop-invariant hoists (`lui $s4`, `move $s3`), i.e. it is loop.c's giv, not a cursor set before the loop; the cursor
step fills the back-edge `bnez` slot and the counter step fills the call-result `beqz` slot.

The source change, and the measured result before and after (scores, the judge used):

`for (i = 0; i < (u32) N; i += 1) { r = f(((s32 *)&TABLE)[i], arg0); if (r != 0) { ...; return -1; } }`
(guard, cursor and label gone). fast_judge and the app's compile_and_diff: saved best 355 -> 0. Steps measured on
the way (fast_judge): clean do-while with the cursor 875; counter step fenced after the call 270; cursor set before
the counter 240; index instead of cursor with the step fenced 345; index with the step at the loop end 50 (the
counter and the giv swap `$s1`/`$s2`); the `for` form 0. decomp-repair family `byte_stride_walk_index_for` emits the
whole change as one child (its fence-opened child is 0 from the exact saved best; the fenced one is 100).

Failed experiments that would otherwise be repeated:

Declaration order of the counter and result, `s32` counter with a cast compare, `++i` in the while test, and
fencing the cursor initialisation all left 50 or worse. The existing walk families (`pointer_walk_index`,
`pointer_walk_to_index`, `counted_call_loop`, `cursor_base_index_for`) gave no child: they want a cursor stepped by
one element in a plain do-while. prove_chain --families all from the saved best stalled at 270.

What is controlled evidence and what is one function:

One function. The `do-while` with the step at the end (50) versus the `for` (0) difference is only observed here,
not traced to the loop.c rule.
