---
title: Immutable loop addresses can rematerialize in the reload scratch register
kind: finding
compiler: SN GCC 2.7.2 AS0004 and AS0001 -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-11
---

Two consecutive display-list commands in an 877-instruction N64 renderer each store a distinct static object's
address as a payload word. With SN GCC 2.7.2 and the AS0004 assembler, each direct address goes into a single-death
local pseudo that the allocator puts in `$v0`. The target uses `$t1` for each `lui`, `addiu` and payload store.

At the end of the function's declaration block, initialize separate `T *const` locals with the two external object
addresses. Use each local in its original payload store. The `.lreg` dump shows two distinct `REG_EQUIV` symbol
pseudos before the outer loop. The `.greg` dump shows reload rematerializing each address in hard register 9
immediately before its original store. The linked diff preserves both relocations and the packet store order.

The isolated ROM judge scored 85 for the direct source, 70 with one immutable address and 55 with both under AS0004.
The live judge using AS0001 recorded 3985 to 3955 for the two-address change. Both compilers used
`-G0 -mips3 -O1 -mgas -meb -mhard-float`.

Sharing a mutable scratch with existing matrix opcode stores kept both address payloads in `$v0` and moved four
previously correct opcode materializations from `$t1` to `$v0`. Before that change the matrix opcode was also an
invariant pseudo that reload rematerialized at its stores. Each immutable address was independently measured in
one function. Eleven register differences elsewhere in the function remained after this change.
