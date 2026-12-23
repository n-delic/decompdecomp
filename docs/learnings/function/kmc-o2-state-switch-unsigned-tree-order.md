---
title: A state word's three-case compare tree is switch ((u32) v) in the tree's own arm order (KMC GCC 2.7.2 -O2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

A 171-instruction N64 menu-state update (KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2`) that had been left inside
its callee's extent: the extent's first `jr $ra` was followed by a new prologue, and the second function called the
first three times. A `split_end` at the second prologue made two functions; the first, a 20-case dispatcher, was
exact at once as a plain `switch` on an `s16` parameter with a `u8` flag parameter (`if (flag) G = arg0;` after it:
every case's `andi $v0, $s0, 0xFF` in the `j`'s slot is that test's tail-merged read).

In the second, m2c drafted GCC's balanced tree for a three-case `switch` on a state word as nested `if`s with empty
arms (`beq v1, 0x11; sltiu 0x12; beqz; li 0xF; beq`):

    if (state != 0x11) {
        if ((u32) state < 0x12U) {
            if (state != 0xF) { } else { state = 0x12U; }
        } else if (state != 0x12) { } else { startCountdown(10.0f); state = 0x11U; }
    } else if (handleStartMenuInput() & 0xFF) { sendSceneMessage(0, -1); state = 0U; }

The source change, and the measured result before and after (scores, the judge used):

The app's judge (`fast_judge.py`, then `compile_and_diff`). The library's chain from m2c's draft reached 830
(`scalar_global_low_view`, `symbol_arg_local_inline`, `masked_flag_join_test`) and stopped. From that 830:

- `switch ((u32) state) { case 0xF: ...; case 0x12: ...; case 0x11: ...; }`, the arms in the order m2c walks the
  tree's leaves (then-branch first): **0**.
- The same arms ascending (0xF, 0x11, 0x12): 575. GCC lays the case bodies out in source order, and the target's
  blocks run 0xF, 0x12, 0x11.
- The switch on the plain `s32` value: 200, one row (`slti` where the target has `sltiu $v0, $v1, 0x12`). The state
  word is unsigned (`extern u32 state;` and no casts was exact too; the first test `state >= 0xF` is `sltiu` as well).

The two calls whose results the target masks (`andi $v0, $v0, 0xFF` after `jal`) return `u8`, and
`reset = G == 2;` is a `u8` local (`andi $v0, $s1, 0xFF` at each read). A hand-typed rewrite of m2c's draft with
those types and the switch was 200 at the first compile and 0 with the unsigned switch.

Failed experiments that would otherwise be repeated:

`compare_tree_switch` (needs every leaf to `return`), `compare_tree_default_switch`, `compare_tree_shared_label`,
`inverted_guard_ladder`, `equality_ladder_chain` and `assignment_tree_switch` give no child on the 830 source.
`embedded_if_tree_switch` describes the shape but gives none either: its `_boundaries` refuses a tree whose leaf
assigns the tested variable (every arm of a state machine does), its `_uncast` strips only `(s32)`, and its children
are ascending and descending only. Repair request 1798025585-2db5 asks for the three.

What is controlled evidence and what is one function:

One function. The arm-order and `(u32)` results are controlled (one edit each from the same 830 source, judged by
the app's judge); that GCC 2.7.2 emits case bodies in source order is what every switch in this project shows.
