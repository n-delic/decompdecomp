---
title: switch arm label copy and sibling spelling
kind: function
compiler: sn-n64-272-0001 -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-05
families: switch_arm_label_copy
---

What the function (or case) looked like and the exact compiler and flags:

A 263-instruction N64 mode handler (SN GCC 2.7.2 profile `sn-n64-272-0001`, `-G0 -mips3 -O1`). A `switch` on a
mode byte; `case 2` tests the mode again, computes a record address `p = byte * 0x510 + 0xA8 + D` and does
`goto block_11;`, a label in the middle of `case 0: case 1:` (which computes the same address, calls a helper and
falls into `block_11: if (test(sp10) & 0xFF) { use(p, ...); } break;`). Saved best at 10: the only rows were
`case 2`'s byte and product chain in `$v1`/`$v0` where the target has `$v0`/`$v1`.

The source change, and the measured result before and after (scores, the judge used):

Two edits, each worse alone, exact together (fast_judge, then the app's `compile_and_diff`):
- `case 2`'s address written as `case 0/1` writes it, `(byte * 0x510) + 0xA8 + D` (pointer arithmetic), instead of the
  search's `{ s32 addend; ...; p = (void *)(addend * 0x510 + 0xA8 + (s32) D); }`, which reassociates to
  `(D + 0xA8) + product`: 10 -> 40 (shape right, registers swapped).
- `goto block_11;` in `case 2` replaced by a copy of the label's run through its `break;`: 10 -> 40 alone, 0 with the
  first edit. Hypothesis (from the `.lreg` dump): the block ending in the jump has only the byte and the product
  chain as local quantities, and the chain outranks the byte (2.0 vs 1.6) and takes `$v0`; with the run in the arm the
  block's contents change and the target's order comes. jump2 cross-jumps the copied tail back, so the bytes match.

decomp-repair `switch_arm_label_copy` (Rust-only, declares `REPAIR_META`) offers the copy alone and the combined child
(the jumping arm's assignment rewritten in the label arm's spelling when both are the same value with casts and
parentheses removed). Run on the saved best it gives the combined child first, judged 0.

Failed experiments that would otherwise be repeated:

- ~25 spellings of the `case 2` address alone (operand orders, `0x51 << 4`, explicit shift chains, `u8`/`s32` byte
  locals, `do { } while (0)` around the byte read, reusing the switch's `u8` local): all 40 or worse; fences 205.
- `prove_chain --families all` on the saved best: nothing improves in 400 judged children; none of the existing label
  families (`goto_arm_label_copy`, `mid_label_run_copy`, `switch_label_arms*`, `goto_run_copy`, ...) fire, because the
  label is not at a block's head and its run ends in `break;`.

What is controlled evidence and what is one function:

One function. The register explanation is a hypothesis from the dump, not confirmed in local-alloc.c.
