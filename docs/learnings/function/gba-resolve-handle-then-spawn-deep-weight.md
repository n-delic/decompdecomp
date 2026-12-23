---
title: a handle resolve before a spawn-and-set-callback block needs a dead bit 16 test and four one-shot loops
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-23
---

A 44-instruction object-state setter: a heap handle read from a fixed slot and resolved against a base
(`ldr r1, =SLOT; ldr r0, =BASE; ldr r6, [r1]; ldr r0, [r0]; ldrh r6, [r6]; adds r6, r6, r0`), then a flag test whose
block spawns an object with five arguments, fills one word and stores a callback through the parameter.

Controlled, from the m2c draft after the address symbols and the `resolve_entry` helper (45, register rows only):
- a dead `if ((u32)entry & 0x10000) entry = 0;` between the `u16` load and the add makes the target's `ldrh r6, [r6]`
  (without it GCC folds the load into the add and reloads into another register), but it swaps the parameter's and
  the pointer's saved registers back: 45 alone;
- the last `if` block inside four `do { } while (0)` puts the parameter in the lower register: 10 alone
  (depth 1 to 3: 45);
- both: 0 (decomp-repair `resolve_entry_guard_four_fences`; `trailing_if_four_fences` for the inline spelling).

Failed without effect on the two last rows: a `do { } while (0)` between the load and the add, a `u32` pointer
variable, a temporary for the offset, ternaries, declaration order (all 720 orders).
