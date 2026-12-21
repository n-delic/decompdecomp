---
title: A store m2c put after a switch belongs in each arm, with a pointer of its own per arm (SN GCC 2.7.2, 185 -> 0)
kind: function
compiler: sn-n64-272-0004 -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

A 30-instruction N64 menu setter: a three-way `switch` on a halfword global (`beq`, `slti`, `beq`), whose arms each store
a table address and an entry count into one global menu record. The target shares the last store, `sh $v1, 0xE($v0)`
in the slot of `jr $ra`, so m2c wrote it once after the switch, from a pointer and a count that every arm sets. Only
register and order rows were left: the record's address in `$a0` where the target has `$v0`, the table's in `$v0`
where the target has `$v1`.

The source change, and the measured result before and after (scores, the judge used):

App judge, 185 -> 0, no profile change. The plain source is exact: each arm writes `record.items = TABLE; record.count = 6;`
and breaks, the record a typed global. The compiler merges the arms' identical `sh` itself (cross-jumping, after
register allocation). Steps from the saved best, `fast_judge.py`:

- the store in each arm with its literal count, one pointer local shared by the arms: 150;
- a pointer local per arm as well (or the typed global, no pointer): 0.

A pointer set in three arms is one pseudo for global.c, coloured after the block-local table addresses have taken `$v0`
(`explain_regs.py`). One per arm is block-local and gets `$v0` first.

`sn-n64-272-0006` with `-O2` gives 0 for the same C, so this function does not tell the two builds or the levels apart.

Failed experiments that would otherwise be repeated:

- The count's assignment moved to each arm's end, the store left after the switch: 635.
- The store in each arm through the count variable, nothing else changed (`switch_tail_arm_order`): 335.
- The record as a `u8` array with `*(s16 *)(record + 0xE)` in each arm and no pointer: 1950 (the addresses fold into
  separate `lui` pairs); a typed record keeps the base register.

What is controlled evidence and what is one function:

One function. decomp-repair reaches it with `prove_chain.py --families
switch_tail_arm_order,case_temporary_split,arm_result_constant_sink --combine 10` (185 -> 150 -> 0); no single child
does, so one combined child of `switch_tail_arm_order` is on the repair list.
