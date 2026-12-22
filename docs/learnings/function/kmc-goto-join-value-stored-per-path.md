---
title: A goto-joined value stored once is a store on each path, cross-jumped back into one (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 53-instruction actor-label setup in an N64 racing game (KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2`). It picks a
halfword from a word field and the player count, stores it at +0xE, then sets a rectangle and calls a refresh; one
path calls a setter and returns instead. m2c wrote the pick as a goto join into the else arm:

```c
if (idx < 4U) {
    t = idx * 7;
    v = t + 0x81;
    if (playerCount == 1) {
        v = t + 0x92;
    }
    goto block_6;
}
if (playerCount == 1) {
    setActorFlagAndRefresh(arg0, 1);
} else {
    v = ((idx - 4) * 7) + 0xA3;
block_6:
    M2C_FIELD(arg0, s16 *, 0xE) = v;
    ...
```

The target computes each value into `$v0` (the default's `addiu $v0, $a1, 0x81` in the `bne` slot, the override in the
`j` slot) and has one `sh $v0, 0xe($a0)` at the join. Ours kept `v` in `$a2` and scheduled `subu` (the `* 7`) above the
`playerCount` load.

The source change, and the measured result before and after (scores, the judge used):

The app's standalone judge (`fast_judge.py`), confirmed by `compile_and_diff`:

| step | score |
|---|---|
| saved best (do-while fences from the search) | 140 |
| m2c's plain form (fences opened) | 340 |
| 1. the store on each path: `if (playerCount == 1) { F = (s16) (t + 0x92); } else { F = (s16) (t + 0x81); } goto block_6; ... F = (s16) (...0xA3); block_6:` | 60 |
| 2. the `0x1C` and `0x1E` stores before the `0x2C` reload that follows the join (`staged_store_rise`) | 0 |

Why (read from the rows, not from the passes' dumps: a hypothesis): `v` crosses the join, so it is a global pseudo and
global.c gives it a register of its own; three per-path stores leave each value block-local in `$v0`, and jump2's
cross-jumping merges the three identical `sh $v0, 0xe($a0)` into the one the target has.

Both steps are library repairs now: step 1 is the JSON rule `goto_join_store_into_arms`
(RetroReversing/decomp-repair#4080), step 2 was already `staged_store_rise`. From the plain form,
`goto_join_store_into_arms` then `staged_store_rise` reach 0.

Failed experiments that would otherwise be repeated:

- The inner `v = A; if (c) { v = B; }` as an `if/else` alone, with the single store kept at the join: 340 (no change on
  the plain form); on the fenced best it fixed `$v0` but laid the arms out backwards (670; `!=` first: 630).
- The goto rewritten as an `if / else if (return) / else` chain with the one store after it: 340 (layout right, `v` in
  `$a1` and `bnel`). With the stores per arm instead: 60. Retyping `v` as `s32` or the product as `u32`: no change.
- One local for both picked values (`+0xE` and the `+0x22` value): 580; it loses the `lui $at; addu; lbu %lo` table
  read.
- The table index as `(idx >= 4) ? 0x30 : 0` instead of `-(idx >= 4U) & 0x30`: `beql` instead of `xori; negu; andi`.

What is controlled evidence and what is one function:

One function. The rule's child was checked with the built `decomprepair` (`run rule:goto_join_store_into_arms`) and
judged 60, the same as the hand edit, and produces no child on the chain form or the matched source.
