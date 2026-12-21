---
title: SN GCC 2.7.2: `%lo` added again at each use off one saved `%hi` is the global itself, not a pointer local
kind: finding
compiler: sn-n64-272-0006 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

A 48-instruction N64 message loop: three queues created, then receive, call with the message's fields, reply, forever.
The target keeps only the first queue's high half in a saved register and adds the low half again at every use
(`lui $s0, %hi(Q); addiu $a0, $s0, %lo(Q)`, then `addiu $a0, $s0, %lo(Q)` before the loop and in its back jump's slot).
The saved best held the queue in a pointer local (`void *q = Q;`), which gives `move $a0, $s0`. The range's compiler was
`gcc-2.7.2-kmc`; the function was built with `sn-n64-272-0006 -G0 -mips3 -O2 -mgas -meb -mhard-float`.

The source change, and the measured result before and after (scores, the judge used):

One edit: the local dropped and the global written in the loop's call. The app's standalone judge:

| source | KMC 2.7.2 | 0004 | 0006 |
| --- | --- | --- | --- |
| saved best, `void *q = Q;` | 565 | 765 | 705 |
| the global at each use | 758 | 60 | 0 |

The edit is worse under the wrong compiler and exact under the right one, so neither the edit nor the compiler looks
right alone. The 0004 build's 60 is one order pair: `lw $a0, 0x14($v0)` before the `move` of the next argument.
The repair is the decomprepair rule `initialized_symbol_pointer_inline` (the initialiser spelling; a separate `q = Q;`
statement was already `array_pointer_local_inline` and `symbol_arg_local_inline`).

Failed experiments that would otherwise be repeated:

Under KMC, a dozen compiles moved the pointer local, its type and the constant's declaration: never below 565. Under 0006
the reply's constant must stay a local set at the top (`s32 msg = 0x...;`): written as a literal in the call it scores
714. `-O1` gives 440 or worse under both SN builds.

What is controlled evidence and what is one function:

One function. The table is controlled (one edit, one compiler changed at a time); the reason inside the compiler was not
traced.
