---
title: a slot read fresh at every use, a point array field read per coordinate, and a dot product on the stored array copies (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

An N64 racing game's track-side test, 107 instructions, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2` (the project's
profile, unchanged). It stores an object's direction (two record members) into elements 2 and 3 of a local `f32 v[4]`,
then walks a track slot's points (`*(u16 *)(slot + 0xA)` of them, `*(s32 *)(slot + 0xC)` a table of 6-byte points):
for each point within range it stores `dx`, `dz` into `v[0]`, `v[1]`, takes the side from the sign of the dot product
with the direction, and returns the index where the side first changes. The target reloads the slot table global
(`lui; lw trackSlots`) in the loop test and reloads the point table field (`lw 0xC($a0)`) for each coordinate, and keeps
the direction in float registers copied in the preheader (`mov.s $ft3, $fv1; mov.s $ft2, $fv0`).

The source change, and the measured result before and after (scores, the judge used):

A clean rewrite from the target matched at once (2810 -> 0; the saved best was an m2c draft with search edits). The
loop as `for (i = 0; i < *(u16 *)((arg1 << 4) + trackSlots + 0xA); i++)`, the slot written out at every use as the
matched neighbour `updateTrackSlots` does, and the dot product as `v[0] * v[2] + v[1] * v[3]`. Reverting one edit at a
time from the match (app's judge-worker, `fast_judge.py`):

| reverted edit | score |
| :-- | --: |
| the slot cached in an `entry` local before the loop | 1550 |
| the point pointer cached in a `rec` local per iteration | 810 |
| the dot product reading the table members (`D[i].mC`) instead of `v[2]`, `v[3]` | 1085 |
| `dx`/`dz` locals stored into `v[0]`, `v[1]` | 0 (no effect) |

`prove_chain --families all --max-judged 0` from each reverted state: the `entry` local is undone by
`counted_for_to_while` then `single_use_inline` (1550 -> 1290 -> 0); the `rec` local by `single_use_inline` then
`store_run_move` (810 -> 60 -> 0); the dot product had no improving child among 409. That step is now the rule
`stored_element_member_reread` (decomp-repair #4360), whose one child is the match.

Why (hypothesis, not read in the compiler source): the stores to `v[2]`, `v[3]` are frame memory at constant offsets
the loop never stores to, so loop.c moves their loads out of the loop and cse gives them the stored registers; the
table members, read through `lui; addu $at, $a3` addresses, stay loads in the loop.

Failed experiments that would otherwise be repeated:

Earlier agents (2810, 23 attempts) tuned the m2c draft: a base/offset split, a row-offset temporary, the flag test's
branch order, and local repairs; none moved the loop's reloads, which come from the cached locals.

What is controlled evidence and what is one function:

One function. The per-edit scores are controlled (each from the exact match with one edit reverted).
