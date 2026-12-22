---
title: A menu's balanced compare tree is a switch, and m2c's (s32) &G is G's value (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

An N64 menu handler of 378 instructions (KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2`), saved best m2c's draft at 4025.
A matched function in the same file (a two-entry select menu) has the same opening (two actors spawned, their `0x1A` byte
set, a highlight once), the same `0x400`/`0x800` cursor blocks and the same `p2ModeFlag` arms: its C was the whole start.
The confirm button's arm is GCC's balanced decision tree for a dense four-case switch: `beq $v1, $s0(=1)`, `slti 2`,
`beql` to the high half, `beqz` for 0, then `beq 2`, `beq 3`, `j DEFAULT`, with cases 0, 1 and 2 sharing the tail
`sw $v0, nextMenuState; sw $zero, flag` (jump2's cross-jumping; an earlier block outside the tree jumps into its second
store). Elsewhere `lw $v1, %lo(cursor)`, `bne $v1, 3`, then `sw $v1, %lo(nextMenuState)`: the cursor's value stored.

The source change, and the measured result before and after (scores, the judge used):

Written from the twin and the target in one go, it was exact at the first judge (`fast_judge`, then the app: 0). Taken
apart afterwards, on the app's judge-worker:
- m2c's goto ladder (`if (v != 1) { if (v >= 2) { var_v0 = 2; if (v != var_v0) { if (v != 3) goto block_35; ... } } if (v != 0) { block_35: ... } }`)
  written as `switch (v) { case 0: .. case 1: .. case 2: .. case 3: .. default: .. }`, each case with its own copy of the
  join's tail (`nextMenuState = 2; flag = 0;`), `var_v0` dropped; case 1's guarded body as `if (screenMode == 5) break;`:
  4025 -> 500.
- m2c's `nextMenuState = (s32) &cursor;` written as `nextMenuState = cursor;`: 500 -> 0. On the draft alone it is worse
  (4025 -> 4590), so it only pays off once the tree is a switch.
- Spelling that changes nothing: `break` or `return` at a case's end, `else if (b & 0x8000)` or a `return` closing the
  `0x4000` arm.

The `&` step is decomp-repair rule `m2c_address_of_loaded_global` (#4478). The switch step is on the repair list as
1797958227-1f8a, a second shape for 1797935075-e78d (the same tree in a sibling menu, its default past the enclosing `if`).

Failed experiments that would otherwise be repeated:

- `prove_chain.py` from the draft (all families, 400 judged): 4025 -> 4020 (`later_local_reuse`) and nothing else.
- Every built-in JSON rule on the draft (824, `--only rule:<id>` each, the target renamed as the app does): no child
  holds a `switch`; the best child was a regression.

What is controlled evidence and what is one function:

One function. The tree's shape (pivot 1, `slti 2`, `beql` with the next constant in its slot) is GCC 2.7.2's for four
dense cases below `case_values_threshold`; the same tree is in the sibling of request 1797935075-e78d. In this game's menu
handlers, look for a matched sibling first: the twin's C made the rest of the function exact unchanged.
