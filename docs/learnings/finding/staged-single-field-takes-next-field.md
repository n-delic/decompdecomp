---
title: staged single field takes the next field of the pixel, the new field first
kind: finding
compiler: sn-n64-272-0004 (SN GCC 2.7.2) -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-21
---

A 50-instruction N64 function that packs three colour arguments into a 5551 pixel and stores it through two pointers in
a counted loop. The saved best sat at 30 through 46 attempts: register rows only, the pixel and the loop counter in
each other's registers (`or $a0, $v0, $v1` and `move $v1, $zero` in the target, `or $v1, $v1, $v0` and
`move $a0, $zero` in ours).

What says it is not a declaration or loop question: the target's last `or` names the last field (`$v0`, the
`srl`/`andi`) before the accumulated ones (`$v1`), and writes a third register.

The change, 30 -> 0 (`fast_judge.py`, then recorded as a match by the app):

```c
/* 30 */                                     /* 0 */
hi = (r << 8) & 0xF800U;                     hi = ((r << 8) & 0xF800U) | ((g << 3) & 0x7C0);
px = hi | ((g << 3) & 0x7C0)                 px = ((b >> 2) & 0x3E) | hi;
        | ((b >> 2) & 0x3E);
```

A matched sibling with the same pixel code spells it this way, which is where it was read from: look at the closest
matched neighbour before the allocation dumps.

Repair family: `or_stage_absorb`. It already emitted both edits as one child, but only for a stage that held two fields
or more; it now takes a stage of one computed field too (a full-width local; a copy or a constant is left alone).

Failed experiments that would otherwise be repeated:
- the last field first in the unsplit chain, `px = ((b >> 2) & 0x3E) | (hi | ((g << 3) & 0x7C0))`: 440 (the field is
  computed before the others). `or_operand_commute` offers exactly this child, so a greedy chain drops it;
- the split alone with the old operand order: 30, unchanged (recorded by an earlier agent);
- `u16`/`u32` counter, declaration order, loop weight scopes: 30 or worse (earlier agents);
- `prove_chain.py --families all` from the saved best before the change: 487 children, none under 30.

Controlled or one function: one function, one compiler. Why the counter then gets `$v1` is not isolated: the allocation
priorities are the same in both dumps (pixel 1.00, counter 1.56), and SN's compiler source is not public.
