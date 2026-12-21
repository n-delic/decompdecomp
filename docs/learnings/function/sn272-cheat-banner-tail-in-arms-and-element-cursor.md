---
title: A picked string's draw call in each arm, an element pointer at the loop head and a halfword compare: a cheat-code checker from a plain rewrite (1780 -> 0)
kind: function
compiler: sn-n64-272-0006 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

An N64 cheat-code checker of 182 instructions. While a banner timer runs, it draws a cheat's name centred, in random
colours, and under it ON or OFF. Then it walks 16 records of 16 bytes, each holding a button sequence, a slot and a
position, and advances or resets each one's position against the pad's pressed buttons. Its profile was SN GCC 2.7.2
build 0004 and the saved best stood at 2950. That best scored 1780 under build 0006, and existing repairs took it no
further than 1775. A plain rewrite from the target scored 1488 at once and 0 after three edits. The app applied build 0006
to this function only, through an exact `compiler_experiments` trial.

The source change, and the measured result before and after (scores, the judge used):

Isolated judge, version 2 scores, build 0006. Each "undone" score is the exact C with that one edit undone:

| edit | undone |
| --- | --- |
| ON/OFF picked into a local and drawn once becomes the width call and the draw call in each arm, with the string literal | 710 (`if`/`else` picking it: 1003) |
| the record cursor `p = T; for (..; i++, p += 16)` becomes `p = &T[i]` at the top of the body | 2506 |
| the first sequence compare, read `*(s32 *)` at a `* 2` offset, becomes `u16`, as the target's `lhu` and the second read say | 200 |
| the global store made in both arms of the slot flip becomes one store after the join | 270 |
| the countdown written `if (--G <= 0)`, with no temporary | 15 |
| m2c's `goto` loop becomes a `for` | 1770 |

- **Arms:** cse follows each arm from the block before it. In each arm the font's address, 0x140 and 0xFF stay in the
  saved registers the first draw gave them, and jump2 merges the identical tails again: the target has the string's
  two `addiu` in the arms and one tail. Written once after the join, cse stops at the join's label and sets them up again.
- **Cursor:** written at the loop head, the cursor is a giv, so the loop has fewer insns. More invariants then pass
  loop.c's threshold: 0xFFFF, the slot table, 0x12 and the timer's `%hi`. These are the `ori $s6`, `addiu $s5` and
  `lui $s4` the target hoists. The global stored once after the join keeps its `lui` in the loop, as in the target.

decomp-repair rules `halfword_scaled_word_read` (200 -> 0), `selected_value_tail_into_arms` (710 -> 70, then the existing
`branch_pointer_lifetimes` 70 -> 0) and `loop_cursor_element_at_head` (2506 -> 0) make the first three edits
(decomp-repair#3941). The existing families make the rest: `common_arm_tail_hoist` the store, `arm_scoped_scratch` the
countdown and `goto_backward_loop` the loop.

Failed experiments that would otherwise be repeated:

- The saved best's `do { } while (0)` fences around the store in each arm, and earlier notes' plans for frame
  padding and out-of-line `goto` layouts: none of them is in the exact C.
- Keeping the cursor stepped in the `for` header (1420), or setting it only inside `if (pressed != 0)` (780).
- Converting the best's `goto` loop to `for` without the cursor change: 1580 -> 2966, worse alone.

What is controlled evidence and what is one function:

The table is controlled (one edit undone at a time), from one function. The cse and loop.c explanations come from
build 0006's `.loop` dump: 54 real insns with the old shapes, where `0xFFFF` was "not desirable", against 52 with the
new ones, where it was hoisted.
