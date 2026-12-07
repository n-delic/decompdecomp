---
title: ido state machine tail label
kind: function
compiler: IDO 7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-07
---

What the function (or case) looked like and the exact compiler and flags:

A 140-instruction N64 per-slot state machine (`u8 f(s32 i)`): a float from a call, an `abs` compare that clears a
byte state, two guarded transitions that set the state and call a notifier, then `if (state == 1) {...}` and
`if (state == 2) {...}` blocks that step a halfword counter and end in `if (flag) a; else b;`, returning the counter.
Compiled with the flags above (the function's own profile; ido-5.3 gives the same scores).

The source change, and the measured result before and after (scores, the judge used):

- The saved best (45) was m2c output with a 0x48 frame. Written plainly with only `f32 f; s32 s;` as locals (every
  further local, pointer or index temporary grew the frame to 0x30 or more): frame right, 265.
- m2c's `dummy_label_N: ;` after the second block's inner if/else is what makes the tail match: an empty label right
  after the `} else { ... }` that ends the `if (counter == -1)` block took it 265 -> 20 (the final read-back moves to
  `$a0`, the else arm's store goes into the branch delay slot). Removing that label from the saved best costs 245.
- The second block's two stores in the order `state = 3; counter -= 1;` (the first block's order): 20 -> 0, app judge
  byte-identical.

Failed experiments that would otherwise be repeated:

- A 4-argument call to the notifier with `i` as an argument puts `i` in `$s0` (1985); the target's `$a1`..`$a3`
  roles come from the one-argument call already.
- A pointer local for the state byte, a counter pointer, an `s16` value local or `register` all grew the frame.

What is controlled evidence and what is one function:

The label effect is controlled on this function (remove it: 20 -> 265 and the saved best 45 -> 290); the decomp-repair
family `nested_if_tail_label` proposes it. Why IDO keeps the label as a block boundary is a hypothesis.
