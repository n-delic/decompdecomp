---
title: old_agbcc: a member product's registers follow a volatile read of its second member
kind: finding
compiler: old_agbcc -mthumb-interwork -O2
evidence: controlled
date: 2026-12-24
---

A GBA draw loop (316 instructions) clears a buffer of `info->m1 * info->m4 * 2` bytes in three places (`u8` m1,
`u16` m4). The target is `ldrh r1; ldrb r0; muls r0, r1; lsls r0, #1`. Plain C gives
`ldrh r2; ldrb r3; adds r1, r2, #0; muls r1, r3; adds r0, r1, #0; lsls r0, #1`.

The source change: `*(volatile u16 *)&info->m4 * info->m1 * 2` (a volatile member declaration does the same), all
three sites together: 2250 -> 0 on the app's judge. The same function also needed the flag word
`ctx->mC & 0x20` read volatile (the `ldrh` then comes before the `movs r0, #0x20`) and the state pointer as an
`extern` symbol rather than a literal-address cast.

Failed: every plain operand order, `sizeof(u16) *` in front or behind (the shift moves before the `ldrb`), `<<= 1`,
inline size helpers, locals for either factor, a volatile first member (2245-3220).

Controlled: the score pair above, the same source with and without the edit. One function.
decomp-repair rule: `arm_mul_member_volatile_swap` (needs the pin); the volatile flag read is already
`thumb_member_read_volatile_typeof_one`.
