---
title: a step by zero of a halfword field leaves a dead `lhu` (SN GCC 2.7.2)
kind: finding
compiler: SN GCC 2.7.2 (sn-n64-272-0006) -G0 -mips3 -mgp32 -mfp32 -O2
evidence: controlled
date: 2026-12-21
---

A 532-instruction N64 score-table drawer steps its sprites down a row at a time. For each one the target has
`lhu $v0, 0x28($v1); lhu $v0, 0xA($v1); addiu $v0, $v0, 0x28; sh $v0, 0xA($v1)`: the first load is overwritten by the
next one. m2c leaves a dead load out of its draft, so every draft is one `lhu` short at each site.

The source steps both coordinates, one of them by zero: `p->x += 0, p->y += 0x28`, which is what a macro
`MOVE(p, dx, dy)` with `dx` 0 gives on `s16` fields. The compiler drops the store of the unchanged value and keeps the
load. With the nine steps written this way the function is exact; removing only the zero steps from the exact source gives
2330. Three more functions of the game (a sprite mover, two animation updates) needed the same.

A load whose register the next instruction overwrites, off the same base, is therefore a statement to write, not noise.

Controlled on the one function (undone alone, all sites together); the others only confirm it. On the repair list as
"Dead halfword load before a field step": the offset has to be read from the target, which a JSON rule can't do.
