---
title: IDO -O2 relocation loop, a field's self-update stored before its sibling, and a draft with no case labels
kind: function
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 130-instruction loop in an N64 puzzle game that turns the offsets of a display-list table's records into addresses.
Each record's kind (`lw $v1; beqz; beql $v1, $s5; beql $v1, $s6; beql $v1, $s7`, constants 1, 2, 3 and `0x14` kept in
saved registers) picks an arm, and kind 0 has a jump table of seven more. The project's profile is `-O1 -mips2`; the
filled slots, `beql`/`bnel`, the saved constants and all 11 nearest matched neighbours say `-O2`. Two of the arms end:

```
lw $t5, 0x2C($v0); sw $v0, 0x0($s0); multu $t6, $fp; mflo $t7; addu $t8, $t5, $t7; addiu $t9, $t8, 0x4; b L; sw $t9, 0x10($s0)
```

The source change, and the measured result before and after (scores, the judge used):

App judge, `fast_judge.py`, then `suggest`, which saved the match and the `-O2` profile for this function.

From a hand-tuned near-match (50, register rows only):

1. `t = E; p->x0 = v; p->x10 = t;` in the two arms, written `p->x10 = E; p->x0 = v;`: 25. The named sum lives in `$v1`,
   where the target has `$t8`/`$t9`; the target's early `sw $v0, 0x0($s0)` is as1 filling the load delay, and the other
   store went to the branch's slot.
2. The scaled index first in the last arm's sum, `p->x10 * 8 + q->x44`: 0.

From m2c's draft (its case labels present, the callees' matched prototypes), 470 under `-O2`: the same two arms (m2c
writes the sibling's store first) 155, the sums' operand order 60, and in the setup the copy
`arg1->x20 = arg0->x8;` before `arg1->x10 = arg0;`, not last, 0.

decomp-repair `field_update_before_sibling_store` and `owner_field_copy_before_owner_store` (#4431) are the store
orders; `single_field_record` or `allocation_lever` does the sums. The chain is 470 -> 155 -> 60 -> 0 from the draft
and 50 -> 25 -> 0 from the near-match.

Failed experiments that would otherwise be repeated:

- `base->x2C + index * 0x14 + 4`, the base first as the target's `addu` prints it: 70 against 25.
- 20 of the 24 orders of the setup's four statements keep the 60; the four exact ones have the copy, the owner's
  store and the read of the record's list pointer in that order (the count's read may sit anywhere).
- The saved best (10109) was a wrong program: the project's first drafts had lost every `case` line, so IDO dropped the
  arms as unreachable and the short code scored better under `-O1` than any complete program (19755 and up). 72
  attempts and hundreds of permuter trials started from it. Check that a saved best's `switch` has its labels before
  tuning it; `redraft` with the callees' prototypes gives them back.

What is controlled evidence and what is one function:

One function, one profile. That as1's scheduling explains the early sibling store is a hypothesis (IDO has no source);
the scores of each edit alone and together were measured on this function.
