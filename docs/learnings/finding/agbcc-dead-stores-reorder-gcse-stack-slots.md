---
title: agbcc dead stores reorder gcse stack slots
kind: finding
compiler: old_agbcc -mthumb-interwork -O2 (GBA)
evidence: verified
date: 2026-12-24
---

A 286-instruction sound-engine buffer size function whose every instruction and register was right, with three stack
slots rotated (`str r2, [sp, #0x10]` for a reloaded member pointer, a `strh` flag word and a shifted value in
`[sp, #0x14]` and `[sp, #0x18]`).

Initialising the four uninitialised locals to 0 (`s32 max = 0; u32 i = 0;` ...) made it exact (608 -> 0, app judge).
The stores are dead and removed again, but gcse still sees them: three to ten dead stores before the body gave 0, one,
two or eleven to fourteen did not, and the pattern repeats as the count grows. Hypothesis: the size of gcse's
expression hash table follows the insn count, the table order numbers the reaching registers, and reload gives stack
slots in register number order.

The same function needed, each on its own:

- `*(volatile u16 *)&p->rate == 0xFFFF` (or through `__typeof__`): the target loads the member into a scratch
  register before the constant and reads it again in the other arm (2520 -> 0 as the last step).
- A division helper the unit declares `__attribute__((const))`: a saved member is then reused after the call.
- The loop's bound and elements read as `p->song->...` in the loop, not through a local: a local pointer lets the loop
  optimiser step a pointer through the array, which the target does not.

Failed: declaration order, unused pad locals and moving the pointer local did not move the slots.

The rules `zero_init_scalar_locals` and `volatile_sentinel_member_compare` (decomp-repair #5266) offer the first two.
