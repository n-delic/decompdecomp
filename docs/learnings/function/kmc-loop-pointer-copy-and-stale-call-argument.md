---
title: A pointer copied once before a do-while takes the loop's register; a call argument m2c read from a stale register (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: controlled
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 70-instruction recursive track-index walker in an N64 racing game, `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2`.
With a negative slot it subtracts a count from an index and, in a `do { } while` loop, adds a wrap length until the
index reaches the start segment's entry: both loop reads go through `&gTrackStartSegment`. Otherwise it recurses
on the slot's record, with its two out-pointers passed on unchanged (`$a3` untouched, the fifth on the stack).
The target loads the segment pointer into `$a0`, copies it with `move $a2, $a0` in the guard's delay slot, and
reads `0($a2)` in the loop body and the loop condition.

The source change, and the measured result before and after (scores, the judge used):

The app's judge (`fast_judge.py`, then `compile_and_diff`):
1. The saved best passed `arg4, arg4` to the recursive call (m2c read a stale `$a3`): `arg3, arg4` gave 145 -> 45.
   The target sets nothing in `$a3` in the call's block or the `jal`'s slot, so the register still holds the
   caller's own parameter. This rewrite is decomp-repair rule `call_untouched_register_parameter`.
2. The saved best's search fence (`{ s16 *f; do { f = base; } while (0); v = .. *f ..; }`, a copy for the body's
   read alone, with the condition still reading `base`) became one plain copy before the loop, read by both:
   `p = &gTrackStartSegment; ... q = p; do { v = *arg4 + (D[0] - E[*q].m0); *arg4 = v; } while (v < E[*q].m0);`
   gave 45 -> 0. The copy is a second pseudo that lives only in the loop, so the pointer keeps `$a0` up to the
   loop and the copy takes `$a2`. A block-scoped `{ s16 *q = p; do .. }` is exact too. This rewrite is
   decomp-repair rule `loop_pointer_copy_before_do`.

Failed experiments that would otherwise be repeated:

Reading the global directly in the loop (`gSlotEntries[gTrackStartSegment]`, in a do-while, a compound
`+=` or a `while`) scored 1180: there is no pointer local, so the `lui/addiu` pair is not in a register. The
plain loop reading `base` twice with no copy scored 240.

What is controlled evidence and what is one function:

Both rewrites were run as rules from the C before each fix, chained: saved best 145 -> 45 -> 0, plain form
340 -> 240 -> 0. Neither rule makes a child on the matched source. Before the rules, `prove_chain --families all`
judged all 729 children from 145 and all 731 from 45 with no improvement. This is one function.
