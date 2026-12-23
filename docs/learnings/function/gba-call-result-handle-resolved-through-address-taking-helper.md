---
title: gba call result handle resolved through address taking helper
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: observation
date: 2026-12-23
---

A 74-instruction GBA object spawn: a call returns a `u16` heap handle, it is resolved against the word at 0x03000000,
a flag bit is copied into the result and an animation is set. `old_agbcc -mthumb-interwork -O2`, the app's judge.
The target keeps the result in `r0` and the base in `r1` (`bl; ldr r1, =BASE; ldr r1, [r1]; cmp r0, #0`).

- m2c draft 775; `prove_chain --families all` from it found nothing. A typed rewrite with the resolve in place: the
  result is copied to `r2` and the base takes `r0` (320 to 605 across spellings).
- The resolve as a matched sibling writes it, `static inline void *res(u16 **s, u32 *a)` reading `*a` first and then
  `*s`, called as `u16 *t = call(); res(&t, &BASE)`: the copy of the result is emitted after the base load, so `r0` is
  live and the base takes `r1`.
- The flag write's address set in a local under five one-shot loops (`p = (struct Bits *)(q + 0x28); p->a3 = bit;`,
  the bit read into a local first): the address takes `r0` and the handle follows (585 to 0 at the end; three or four
  loops change nothing). decomp-repair `thumb_member_address_local_deep_weight` (#4965).
- A second name for the parameter (`o = obj;`) for the call's later arguments (`parameter_second_copy` finds it), and
  the byte constant stored first (an inline setter, or `store_value_lifetime`): 0.

Failed experiments: resolve spellings (`u16 *`, `u32`, pointer, one variable or two, fenced base load, the dead bit 16
test) all scored the same; weight ladders on the resolve or on the bit write alone did nothing.

One function. The final source keeps the dead bit 16 test in the helper (10 without it). Repair request for the helper
form: 1798022517-bd80.
