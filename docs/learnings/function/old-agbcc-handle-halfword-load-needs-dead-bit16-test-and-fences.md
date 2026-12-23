---
title: old_agbcc: a handle halfword load stays in the handle register after a dead bit 16 test
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-23
---

A GBA object's setup function (68 instructions: a handle resolved from a member, two "set animation if it differs"
blocks, an indirect callback call), `old_agbcc -mthumb-interwork -O2`. Matched: 625 -> 0.

Steps, each measured with the app's judge:

- Typed records, a `static inline` setter for the animation, the indirect call written as `obj->cb(obj)`: 105.
- A `u16 **link = &obj->member` local and a local for the address of the resolve base, both set before the load: 65.
- `do {} while (0)` around the resolve, the first stores and the first setter call changes which of the link and
  table pointers gets `r3`: 10. The remaining rows were `ldrh r1, [r6]; adds r6, r1, r0` against the target's
  `ldrh r6, [r6]; adds r6, r6, r0`.
- In `u32 p; if (p) { p = *(u16 *)p; if (p & 0x10000) base = 0; p += base; }` the test is never true and compiles to
  nothing, but the load stays in the handle's register: 0. decomp-repair `thumb_handle_resolve_bit16_zero_base`
  has this spelling (RetroReversing/decomp-repair#4945).

Fence depths only worked in combination (the minimal exact set was three around the resolve, two around the stores,
one around the setter and one around both); a search over one fence at a time stops at 10 or worse.

## Not solved: a resolve whose function has no other branch

In two small leaf functions of the same game the target keeps the parameter in `r0` across the resolve, or copies
the resolved handle to `r0` (`adds r0, r1, #0`) before using it. No C spelling tried gave either, on `agbcc` or
`old_agbcc`, at any -O level. Writing the `if (p) p = *(u16 *)p + base;` as inline assembly (so the function is one
basic block) gave both exactly, but the judge refuses `asm`, `register ... asm` included, so nothing was submitted.
Each branch of a C resolve ends a basic block, which is where the parameter or the copy is lost.
