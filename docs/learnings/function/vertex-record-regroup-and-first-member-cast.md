---
title: vertex record regroup and first member cast
kind: function
compiler: SN64 GCC 2.7.2 (sn-n64-272-0001), -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-13
families: cursor_record_regroup, first_member_plain_store
---

What the function (or case) looked like and the exact compiler and flags:

The 481-instruction N64 image blitter of
[display-list-row-values-sunk-into-guard](display-list-row-values-sunk-into-guard.md), saved at 1121 after statement-order
hill climbs. Each visible tile writes four vertices through a global vertex cursor (`D->x = ..; ...; D++;`) and a
`gSPModifyVertex` on the display-list cursor after each vertex. The climb had moved the third vertex's fields around
(`x, rg, s, t, y`, then the command, then `z, ba, D++`). The remaining rows were order and reload-register rows
around vertices 2 and 3, and the two cursors' global stores in the wrong order.

The source change, and the measured result before and after (scores, the judge used):

The judge is fast_judge, and the app recorded the same 0.

| From → to | Change |
|---|---|
| 1121 → 2326 | Vertex 2 written as one record again (`x, y, z, s, t, rg, ba, D++`) with its `gSPModifyVertex` after it, as the other three vertices already were. |
| 2326 → 0 | Vertex 3's `x` written `*(s16 *)D = x >> 12;`, the way vertex 0's already was. |

Applying `first_member_plain_store`'s one child (every vertex's `x` through the cast cursor) to the regrouped source
also gives 0. On the climbed 1121 source the same child changes nothing (1121).

Why: GCC 2.7.2's sched.c (`true_dependence`/`output_dependence`) lets an in-struct store (`MEM_IN_STRUCT_P`, a
member access) through a varying pointer pass a scalar global access. Two varying-address stores, such as a vertex
field and a display-list word, stay in order. So the target's order of whole groups (vertex, then its command) is the
source's order. Inside a group, and for the cursor updates (`sw` to `D_...`), the scheduler is free to choose.

A store through a cast pointer is not in struct. It conflicts with the later `D_801BE558++` global stores, so those
stay behind vertex 3's `x`. This is the target's shape: both `+0x20` and `+0x28` display-list updates come right after
`sh $s5, 0x30($v1)`. With `D->x` they float up above vertex 2's last stores.

Cast at vertex 0 has a second effect: it forces the reload of the cursor (`lw $v1, D_8009B804` again). At vertices 1
to 3 the cursor's value is known from its own store, so the cast shows no reload there.

The assembly order inside one record shows only the scheduler's choice, not the source order. The hill climb
fitted that choice and, by chance, came near. It could not reach the store that decides the dependence.

decomp-repair `cursor_record_regroup` puts each record's member stores back together, moves the statements between
them after the cursor step, and sorts the stores into declaration order. One child also writes every record's first
member through the cast cursor. From the 1121 source, its "declaration order + cast" child is the exact source.

Failed experiments that would otherwise be repeated:
- Each regroup alone, measured from 1121:
  - in the record's own order: 2417;
  - in declaration order: 2326;
  - in its own order with the cast: 350.
- Statement-order hill climbing and annealing (earlier sessions): plateau at 1121.

What is controlled evidence and what is one function:

The match is one function. The sched.c rule is read from the SN64 2.7.2 source
(`toolchains/sn64-gcc-2.7.2-source/sched.c`). The same rule is behind `first_member_plain_store` (a 422-instruction
sprite routine) and `member_store_plain_deref`.
