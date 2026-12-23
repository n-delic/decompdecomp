---
title: agbcc keeps a u8 parameter in r0 when global addresses share the loaded value's local
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: controlled
date: 2026-12-23
---

A 24-instruction GBA setter: resolve a handle pointer (a global and a base word, `*p + base` when not null), then
store `(vol * scale) >> 8` in a byte two fields down. The saved best scored 30, register rows only: the `u8`
parameter sat in r3 and the global addresses took r0.

old_agbcc's local-alloc gives r0 to any block-local address temporary before global.c colours the parameter. The
match keeps the address in the same local as the value, so no temporary exists:

- in the inlined helper, `p = (u16 *) slot; base = (u32) anchor; p = *(u16 **) p; base = *(u32 *) base;`
  (alone 30 -> 60);
- after it, one scratch holds `&scale`, then the scale's value, then the member pointer (alone 220; both 0).

Also needed: the `if (p & 0x10000) base = 0;` test on the `u16` table entry, always false and deleted, which keeps the
`ldrh` in the pointer's own register (without it 10: `ldrh r3; adds r2, r3, r1`).

Failed: casts of the literal addresses (the constant is folded, 1340); `u32` parameter with `vol = (u8) vol` (745);
an inline setter for the store (40, parameter still in r3); `agbcc` instead of `old_agbcc` (935 and worse);
prove_chain with every family from the saved best and from the 10 source found no improving child.

Controlled: the two edits are decomp-repair rule `arm_global_address_scratch_staging`, whose child from the saved
best judges 0. One function.
