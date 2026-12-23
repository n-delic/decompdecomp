---
title: GBA handle resolve kept in one register, and typed rewrites finished by prove_chain
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-23
---

Three GBA object-update functions of 90 to 112 instructions, each resolving a `u16` handle against a base word once and
then using the object across calls (app judge, score 0).

**The resolve.** The target loads both literal addresses, then `ldr r4, [r1]; ldr r0, [r0]; ... ldrh r4, [r4];
adds r4, r4, r0`. Only this spelling gave it:

```c
u16 **slot = &D_slot;
u32 *anchor = &D_base;
u32 o, base;
o = (u32)*slot;
do { base = *anchor; } while (0);
if (o != 0) {
    o = *(u16 *)o;
    if (o & 0x10000) o = 0;   /* never true; keeps the halfword load in o's register */
    o += base;
}
```

Scores on the 90-instruction caller: plain `h = D_slot; base = D_base; o = h;` 20 (the two loads swap), the slot and
anchor locals 10, with the dead bit-16 test 0. Without the `do { } while (0)` it is 25. The dead test and the fence are
scaffolding.

**The rest was typed C plus one `prove_chain --families all` run** on each rewrite:

- an animation stepper (110 instructions; saved best 2085, typed rewrite 730): `field_copy_reread`,
  `constant_operand_local`, `temporary_hoist_block` (755 -> 0). Note that agbcc pads a two-byte union to four bytes, so a
  halfword read as a byte is `*(u8 *)&a->delay`.
- an input handler (112 instructions; saved best 1400, typed rewrite with shared `goto check` 1820):
  `goto_exit_tail_copy` writes the shared check out on each path (1820 -> 0).

**Failed.** For the resolve: inline `resolve_entry` helpers (225: the result is copied out of the helper's register),
`o = D_slot` with a direct `D_base` read (35: the addresses are not both loaded first).
