---
title: SN GCC retains a segment bias across two packet stores
kind: function
compiler: sn-n64-272-0001-as0004 -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-05
---

An N64 graphics routine has two view-matrix setup paths followed by a
shared pair of packet stores. Each stores a physical address difference
plus the same segment bias. The saved function scored 5157. An alternate
SN assembler profile scored 785. The closer variants recovered a
single-precision aspect load, typed the arena field and staged existing
coordinate work. The archived baseline for the final edit scored 45.

The exact source assigns the bias after the existing matrix call in
each arm, before their join. Each packet store assigns the physical
address difference and bias back to the existing scratch and writes
that same result. Both sequences retain their existing address reads
and calls. The app verified a linked score of 0 and applied the
assembler profile for this function.

In isolation, changing the branch-local bias alone scored 70.
Changing only the two destructive store expressions scored 75.
Combining the destructive stores with a bias assignment after the
join scored 160. The paired branch-local assignments and stores
reproduced 0. The measured result depended on both edits in this
function.
