---
title: narrow param store inside constant run
kind: function
compiler: IDO 7.1 -O2 -mips2
evidence: observation
date: 2026-12-07
---

An N64 object initialiser (14 stores after one call, IDO 7.1 -O2 -mips2): the u8 parameter was stored last, the target reloads it (`lbu $t6, 0x1f($sp)`) between the third and fourth constant stores and stores it there. Rows differed only by order (60).

Moving `*(u8 *)(p + 0x1C) = arg1;` up to after the three volatile float stores: 60 -> 0. The thirteen children of `narrow_param_store_hoist` (the store at each place in the run) scored 60, 120, 240, 600, 1110, 1140 and one 0. `late_load_store_hoist` does this for a store of a memory load only.

The parameter has to be narrow (u8, s8, u16, s16): its home-slot reload is what the scheduler places.

One function, verified exact.
