---
title: Scoring routine: cross-jumped score tails, staged velocity sums, base and pointer locals
kind: function
compiler: SN64 GCC 2.8.1 (sn-n64-281) -G0 -mips3 -O2
evidence: verified
date: 2026-12-02
---

What the function (or case) looked like and the exact compiler and flags:

A 970-instruction scoring/spawn routine of an N64 game (SN64 GCC 2.8.1, `-G0 -mips3 -O2 -mfp64`): four counter arms that
each end in "add 0x190 to the owner's score", a spawn loop computing a velocity from `angleCos`/`angleSin` of a random
direction times `p->m34 * 0x199 + 0x266 + ((u32)(r & 0xFFFF) >> 8)`, and field copies into allocated entities.

The source change, and the measured result before and after (scores, the judge used):

Saved best 2465 -> 0 (app judge; every step also scored with the standalone judge-worker):
- The saved best's shared tail added `idx` to a `u32` copy of `&playerScores` (no `* 4`): a real bug; written as
  `((s32 *)&playerScores)[idx] += 0x190` it scores 2925 alone.
- The two `goto` jumps into the labelled `if (v != 0) { score += 0x190; }` copied into each arm (jump2 cross-jumps the
  copies; the shared copy kept another layout): 2925 -> 1585. Family `label_if_goto_copy`.
- Both velocity arms: the shifted term written at each use (no temporary), each sum in its own local
  (`scale`, `scale2`), and the sine call staged in the arm's `cosine` local. Each alone was worse in the else arm; all
  together 1585 -> 1165 -> 975 (family `leaf_block_staging`, combined child). Cause (greg/lreg dumps): with one `scale`
  local assigned twice, the second sum's tie went to the dying term (`addu $s0,$v1,$s0`) instead of the sum (`$v1`).
- Field loads read into a local before a run of constant stores (`late_load_store_hoist`): 975 -> 505 -> 300.
- `temp_a0_2 = p->m48; if (temp_a0_2 != NULL)` written with the entity local (`dead_local_reuse`, 285) and the field
  tested before assigning (`guard_member_copy`, 75): the target loads into `$a0` and copies to `$s2` in the delay slot.
- `&((u8 *)&sEnemyCounts)[i]` read through a base local set before the bare `{ }` scope holding it
  (`symbol_base_local`): 75 -> 0 (the table address lands in `$a2`). Set inside the scope it stays at 75.

Failed experiments that would otherwise be repeated:

Routing arms through the existing `goto` (2985/2725); a `switch` of the four arms (3355); many spellings of the
velocity temporary as a variable before/after the call (all >= 1395); swapping sum operand order (no change); declaring
the angle `s32`, converting it in place, or a separate `dir` variable (identical code).

What is controlled evidence and what is one function:

One function. The chain from the saved best through library families is reproduced step by step (decomp-repair #2465,
#2476); the register explanations are read from this compiler's lreg/greg dumps and are hypotheses beyond that.
