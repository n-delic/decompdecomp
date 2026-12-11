---
title: Keep the adjacent-index add separate from a sort's delay-slot increment
kind: finding
compiler: sn-n64-272-0001 -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-11
---

What the function (or case) looked like and the exact compiler and flags:

A 1,005-instruction N64 asset parser sorts adjacent four-byte records by a halfword key. The loop
index starts at zero and both loop bounds come from an unsigned halfword count minus one. The
target computes the next record's byte offset with a separate `addiu` and `sll`, compares the two
keys, then increments the index again in the compare branch's delay slot. The saved candidate at
105 matched the frame and the other operations. An extra `andi` for the unnecessary halfword
cast on the neighbor expression lengthened the loop and changed two branch displacements.

The source change, and the measured result before and after (scores, the judge used):

- Removing just the narrowing from `((u16)i + 1) * 4` scored 475. The first CSE dump shows that
  this made the later increment reuse the earlier `i + 1` pseudo as a register copy, changing
  allocation across the function.
- With the cast removed, write the increment as `i += ((swap != 0) | (swap == 0));`. The two
  comparisons of the same local are complementary, so the expression is always one. This
  explicit matching scaffold keeps the increment distinct during the first CSE pass and emits
  the target's single delay-slot `addiu`. The combined candidate scored 0 in the isolated linked
  judge and the app verified a byte-identical result under the unchanged profile.
- Using `i += swap | (swap ^ 1);` also scored 0 in the isolated judge for this Boolean-valued local.

Failed experiments that would otherwise be repeated:

Duplicating the increment across the compare arms, moving it to the loop tail, and computing
the first offset in a double-width temporary all regressed. Scaling an index with high bits
cleared or set either retained extra machine operations or folded to one scaled offset plus
four. A ternary with two constant arms collapsed before CSE and scored 475.

What is controlled evidence and what is one function:

The score controls and CSE trace are from one function. The `sort_delay_increment` Rust repair
requires the bounded adjacent-swap source and paired additions in the target assembly before
offering the compound edit. Its tests use a synthetic sort.
