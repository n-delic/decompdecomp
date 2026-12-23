---
title: old_agbcc `cmp #B; bhi default` in a small switch means a third case above B shares the default
kind: finding
compiler: old_agbcc -mthumb-interwork -O2
evidence: observation
date: 2026-12-23
---

A 26-instruction GBA function: `cmp r0,#0x48; beq; cmp r0,#0x48; bhi DEFAULT; cmp r0,#0x44; beq; b DEFAULT`
(`old_agbcc -mthumb-interwork -O2`). A `switch` with `case 0x48`, `case 0x44` and `default` compiles `bne` instead of
the `bhi` (770). A third label above the middle one on the default arm (`case 0x4C: default:`, or `case (0x48) + 1:`)
emits no code of its own and gives the `bhi` (0). `0x49`, `0x4C` and `0x100` all score 0; `0x46` (between the two) 530.

m2c's draft of the same target had lost a jump (`if (x != 0x44) v = 9; v = 0x3D;`), a different program (460).

Library: decomp-repair `switch_extra_case_above_first`, `switch_extra_case_above_second`,
`m2c_ordered_ladder_three_case_switch` (#4833). `switch_empty_case` needs four or more cases.

One function; the bhi rule is GCC's case-tree emission, confirmed only by these measurements.
