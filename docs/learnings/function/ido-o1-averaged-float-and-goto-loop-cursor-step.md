---
title: IDO 5.3 -O1: an average stored before it is scaled, a goto loop's cursor step, and an exit test's unread copy
kind: function
compiler: ido-5.3 -O1 -mips1 -G 0
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 203-instruction texture generator in an N64 puzzle game, IDO 5.3 `-O1 -mips1 -G 0 -non_shared -Xcpluscomm
-Wab,-r4300_mul` (the function's own profile, unchanged): a row loop and a column loop over 16 x 16 bytes, a distance
shaped by an `if`/`else` of double constants, and an inner loop that sums a call's result over five 28-byte records.
The saved best (539) had stack rows (two locals in each other's homes), the inner loop's stores in another order, one
missing `swc1` and one extra `sw`. Earlier sessions read it as a stack-slot swap only.

The source change, and the measured result before and after (scores, the judge used):

Edits from the saved best, scored with `fast_judge.py` (the app's own judge-worker), alone and then chained; the app
recorded the match:

| edit | alone | chained | decomp-repair |
| --- | --- | --- | --- |
| locals declared in descending `spXX` order | 531 | 531 | `ido_sp_declaration_order` |
| `if ((x = y) >= 0x10) { break; }` -> `if (y >= 0x10)`: `x` is reset at the loop's top and never read | 438 | 430 | `loop_exit_test_copy_drop` (new rule) |
| `i = 0; .. loop_8: { ..; i = i + 1; } p += 7; if (i < 5) { goto loop_8; }` -> `for (i = 0; i < 5; i++, p += 7) { .. }` | 359 | 250 | `goto_counted_run_for` (extended) |
| `v = (f32) (((f64) (v / 5.0f)) * 0.5);` -> `v = v / 5.0f; v = v * 0.5;` | 439 | 0 | `local_stepped_in_place` (extended) |

How each one shows in the target: the copy is a second `sw` of the stepped counter in the exit branch's delay slot; the
one-expression average lacks the quotient's own store (`div.s $f18; cvt.d.s $f6, $f18; mul.d; swc1 $f18, 0x2c($sp)`),
since -O1 stores a local at every assignment.

Failed experiments that would otherwise be repeated:

- The header's steps the other way round, `p += 7, i++`: 205. The pointer stepped as the body's last statement with
  `i++` alone in the header: 377.
- `sum = sum + f(..)` without a register local for the call's result: 1000; `sum += f(..)` and
  `register f32 t = f(..); sum = sum + t;` are both exact.
- Moving only one of the two swapped locals (earlier sessions): 841 to 857, since every later home shifts; both move at once.
- The last `mul.d` constant's relocation label (`%hi(D+4)` in the target's listing) stays as a displayed row on the
  exact source: it is an annotation, not a difference.

What is controlled evidence and what is one function:

One function. Each edit was undone and scored separately on it, and the four families chained from the saved best reach
0 on their own (each step the best child of its family).
