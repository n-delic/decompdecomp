---
title: A colour-fade updater: a bit-field word, a 4-byte union slot and a literal store after the quotient (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

An N64 updater of 389 instructions, gcc-2.7.2-kmc `-G0 -mips3 -mgp32 -mfp32 -O2` (its own profile, unchanged), frame 0x80
with every saved register and the `u8` player index spilled to `0x1F($sp)`. It copies a 4-byte rodata colour `{0, 0, 0, 0xFF}`
with `lwl/lwr` + `swl/swr` to `0x10($sp)`, copies that word to `0x14($sp)` with `lw/sw`, packs three clamped channels
(`+ 100`, at most 255) into it with `and`/`or` masks and passes its address on; runs a fade record (counter, per-channel
steps, a mode 2 / mode 3 colour cycle with `s8` up/down channel indices); scans a zone table with two `abs.s` box tests;
and ends with RGBA5551 words (`sll 8; and -0x800`, `sll 3; andi 0x7C0`, `srl 2; andi 0x3E`, `ori 1`) for one or two calls.

The source change, and the measured result before and after (scores, the judge used):

m2c's draft (the saved best) judged 9760. A typed rewrite from the target (records for each stride: 0x2C8, 0x30, 0x54, an
8-byte zone-table header and 0x14-byte zones; one loop counter shared by the zone scan and the two inner flag loops, as the
target's `$s1` shows) judged 3970 at once. Then, each measured with fast_judge (the app's judge) and confirmed in the app:

| edit | score |
|---|---|
| the packed word as `struct { u32 r : 8; u32 g : 8; u32 b : 8; u32 a : 8; }`, one member a statement | 3970 -> 2255 |
| the colour copied through `union { Rgba8 c; ColorBits w; } base; base.c = D; word = base.w;` (frame 0x88 -> 0x80) | 2210 |
| the mode dispatch as `if (mode == 2) { ..; apply } else if (mode == 3) { ..; apply }` (alone 1550) and `if (player != 0) { Alt } else { Half; if (playerCount == 1) Alt }` with the mask `~0x7FF` (alone 1035) | 375 |
| the three clamps in their own `s32` locals (one shared local: 375) | 300 |
| the RGBA5551 word as matched siblings write it, `s32 bits = ((r << 8) & ~0x7FF) \| ((g * 8) & 0x7C0); f(((b >> 2) & 0x3E) \| bits \| 1);`, `bits` declared in each arm's block (function scope: 310) | 210 |
| `fade->counter = 30;` written after the third step's quotient store, not between the second and third | 0 |

Why the union: GCC 2.7.2 gives any BLKmode local (a byte record or `u8 [4]`, with or without an initializer) an 8-byte
rounded slot (`assign_stack_local (BLKmode, size, -1)` from `assign_stack_temp`, function.c), so the word lands at 0x18 and
the frame is 8 bytes too large. The target's object at 0x10 is exactly 4 bytes: a register-mode local that went to the stack
when its address was first taken (`put_var_into_stack`, `assign_stack_local (SImode, 4, 0)`), its bytes written by the
align-1 copy. A union of the byte record and the bit-field word does that (so does `*(Rgba8 *) &base = D;` on a bit-field
local: 2210 too). Read in the compiler source; the rest is this one function.

Why the late literal: the literal's `addiu; sb` goes into the multiply latency of the quotient statement written just before
it (`mult; addiu $v0, $zero, 0x1E; sb; mfhi`), and with it the two quotients' temporaries exchange `$v0`/`$v1`.

The pack's mask: `& 0xF800` is an immediate and stays `andi` everywhere; `& ~0x7FF` is not one, so cse puts it in a register
where two packs share it (`addiu $s0, $zero, -0x800`) and combine narrows the single use to `andi 0xF800`: the target's mix.

Failed experiments that would otherwise be repeated:

- `u8 base[4] = {0, 0, 0, 0xFF};` or `Rgba8 base = {..}` or `base = D;` with a `u32` word and explicit masks: 3970 (frame
  0x88); the masks written by hand rather than bit-fields: 3970 against 2255.
- the mode dispatch as a `switch` with `default: goto done;`: `beq` where the target has `bne`.
- the RGBA5551 word with the blue term first in one expression: blue loaded first (740); with `bits` at function scope or `u32`/`u16`: 310-330.

What is controlled evidence and what is one function:

One function; the frame-slot rule is read in GCC 2.7.2's function.c and stmt.c. From the 210 state the library reaches 0 by
itself (uncapped prove_chain: `dividend_in_place`, the third quotient staged through a local; `store_pair_move` moves the
literal the other way, 175). From m2c's draft, `stack_word_staged_byte_inserts_bitfield` fires but its child does not compile
(an unstaged last insert and the word's initial copy): repair request 1797987435-0eb2.
