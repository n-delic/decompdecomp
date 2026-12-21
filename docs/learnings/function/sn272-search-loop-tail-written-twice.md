---
title: a search loop whose found case makes the tail call itself, over a record table with volatile members
kind: function
compiler: SN GCC 2.7.2 (sn-n64-272-0006), -G0 -mips3 -O2 -mgas
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags: a 73-instruction N64 "start a sound" routine:
a guard on a flag, an assert, a loop over 16 records for a free one, a volume scaled by one of two floats and stored as a
halfword, then an optional callback. `sn-n64-272-0006`, `-G0 -mips3 -O2 -mgas -meb -mhard-float`; it was saved at 1215
under `sn-n64-272-0004 -O1`.

The source change, and the measured result before and after (scores, the judge used): `fast_judge.py`, then the app (0).

- `sh $v0, 0x10($a1); lhu $v0, 0x10($a1); sll; sra` (and `lhu; sll; sra` on the global) is a `volatile s16`: a plain one
  is `lh`. All of the record's scalar members were volatile and its callback pointer was not, which is why only that
  store goes through the loop's reduced pointer (`sw $a3, 4($v1)`). 2550 -> 835 with every member volatile, 565 with the
  pointer plain and the scale as an `if`.
- The scale's store written in each arm of its `if`: 565 -> 305 (rule `float_override_store_arms`).
- The found case makes the callback itself and returns, where the draft had `break;` into the same call after the loop:
  305 -> 75 (rule `search_break_tail_return`). Cross-jumping merges both copies again, so the instructions are the same;
  the address of the last call's argument is no longer hoisted out of the loop.
- The product kept in the scale's local, `s = x * s;`: 75 -> 45 (`reload_temp_inline`).
- The callback parameter copied into a local as the last statement before the loop, every later read through it: 45 -> 0.

Failed experiments that would otherwise be repeated: the copy as a declaration initialiser 75, set in the found arm 15,
only some of the reads through it 15 or more; the guard's value kept in the loop counter (130, the counter's
`move $a2, $zero` disappears); the scale as a ternary (both constants are hoisted); the arms the other way round 200;
the whole tail in each scale arm 3555.

What is controlled evidence and what is one function: each edit above was undone alone on the exact source (no volatile
member 1450, plain global 400, one store 530, `break` 215, no copy 45). That the longer loop is what stops the hoist
(loop.c's threshold) and that the copy's shorter life ranks it above the hoisted address are hypotheses: this compiler
build has no public source.
