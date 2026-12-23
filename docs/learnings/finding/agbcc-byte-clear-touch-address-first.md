---
title: A byte clear whose mask and address land in swapped registers (movs/rsbs in r1, adds in r0): touch the byte first
kind: finding
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags: a GBA animation reset (88 instructions,
`old_agbcc -mthumb-interwork -O2`) resolves a handle, then clears bit 3 of a byte at +0x28. The target is
`adds r1, r2, #0; adds r1, #0x28; movs r0, #9; rsbs r0, r0, #0; ldrb r3, [r1]; ands r0, r3; strb r0, [r1]`. Every
spelling of the clear (bit-field, `&=`, pointer local, staged `int` mask) either put the address in r0 and the mask in
r1, or emitted the mask before the address.

The source change, and the measured result before and after (scores, the judge used): an earlier statement that reads or
writes the same byte, `*((u8 *)obj + 0x28) += 0;`, before the staged clear `m = -9; m &= *p; *p = m;`. It emits no code;
the address is computed first and the mask stays in r0. 35 -> 0 (the `E = (u8) (m = -9, m &= E);` form) and
120 -> 0 (the braced `s32 m` form) in the app's judge worker. `E = E;` in its place also scored 0. Decomp-repair rule
`thumb_byte_clear_address_first` (PR 4964).

The same function's other rows: the handle inline helper with a dead `if (e & 0x10000) e = 0;` (the loaded halfword is
then added in its own register, 45 -> 35), and `do { } while (0)` fences on several statements at once to order the
global registers (110 -> 45; no single fence moved the score, found by a random search over fence ranges).

Failed experiments that would otherwise be repeated: the bit-field store alone, `*p &= ~8` (1750), a named address
pointer with any mask width, the staged mask without the earlier access (35 or 120), and every one-statement fence depth
from 0 to 6.

What is controlled evidence and what is one function: one function. That the earlier access makes the address a value
the compiler already holds is a hypothesis, not checked in the compiler source.
