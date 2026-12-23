---
title: thumb arm default weight fences
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: observation
date: 2026-12-23
---

A GBA object hit handler (92 instructions) resolving a u16 handle, then an early-return flag write and two arms that give a
local a default. old_agbcc -mthumb-interwork -O2.

Typed records and held slot/base addresses reached register differences only (app judge 585 -> 345): parameter, "amount"
local and resolved pointer rotated between r2, r3 and r4. GCC 2.x weights a reference by loop depth, so
`do { } while (0)` changes allocation priority (`-dl` shows the reference counts):

- `p->flags |= 4;` in four nested one-shot loops, `v = 0x14;` in one and `v = 0;` in two: 340 -> 50. All three are needed
  (four loops alone leave 75).
- A dead `if ((u32)p & 0x10000) p = 0;` between the u16 offset load and the add: 50 -> 0 (the target loads the offset into
  the pointer's own register).

Both are decomp-repair rules (`thumb_arm_weight_fences`, `thumb_handle_resolve_bit16_guard`, decomp-repair #4936).

Did not help: agbcc (1000), -O1, -fno-cse-* and -fno-gcse flags, a handle-resolve inline with a returned value.

One function; the loop-depth weighting itself is how the compiler works, the chosen depths are what this one needed.
