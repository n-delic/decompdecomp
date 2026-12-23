---
title: A hand-spelled one-bit insert is a u8 bit-field store of a u32 local (old_agbcc)
kind: function
compiler: old_agbcc -mthumb-interwork -O2 (GBA)
evidence: verified
date: 2026-12-23
---

A 38-instruction GBA object setup, `old_agbcc -mthumb-interwork -O2`, judged by the app. The target builds the
destination byte's address (`mov r2, ip; adds r2, #0x28`) before it loads and masks the source bit (`ldrb; ands`).

m2c's draft (searched to 480) spelled the insert by hand: `f = (u8) ((k = -9, k &= f) | ((1 & x) * 8));`.
Written as a bit-field store it matches only with the bit in a `u32` local first:

    u32 bit = obj->flags & 1;
    arg0->a3 = bit;          /* u8 a0:3; u8 a3:1; */

Scores: from the searched best, the one rewrite 480 -> 0. `arg0->a3 = obj->flags & 1;` without the local scores 120
(the source is loaded first). A `u8 b0:1` or `u32 b0:1` source bit-field instead of `& 1` scores 460.

The library's `temporary_hoist` finds the local once the bit-field exists (120 -> 0). The bit-field rewrite itself is
decomp-repair's `thumb_bit_insert_bitfield` rule (#4916). One function; the rule's other bit positions are not
confirmed on a match.
