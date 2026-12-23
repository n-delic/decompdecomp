---
title: old_agbcc, a handle resolve through a member's address needs the address in four one-shot loops
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

A 172-instruction GBA object state: resolve a heap handle held in a member (`adds r6, r4, #0x84; ldr r0, =BASE;
ldr r7, [r6]; ldr r0, [r0]; ... ldrh r7, [r7]; adds r7, r7, r0`), a random draw, two random-range stores with a
callback install, and two inline `set_anim` calls, the second on the resolved record behind a re-read of the member
(`ldr r0, [r6]`). old_agbcc -mthumb-interwork -O2. Saved best (m2c draft): 5895.

The source change, and the measured result before and after (scores, the judge used):

- A typed rewrite with the `RandN`/`RandRange` helpers and an inline `set_anim`: 345 at the first compile.
- The resolve as an inline taking the member's address, the address loaded before the base value
  (`u32 *an = &BASE; u32 h = (u32)*p; u32 b = *an;`): 50 (only the address and the resolved value in each other's
  registers).
- The dead bit 16 test on the offset (`h = *(u16 *)h; if (h & 0x10000) b = 0; h += b;`): the `ldrh` lands in the
  handle's own register, but the address and the handle stay swapped (40).
- The member's address in a local set inside four one-shot loops
  (`do { do { do { do { slot = &self->m84; } while (0); } while (0); } while (0); } while (0);`), the resolve and the
  later test both through `slot`: 0 (app judge). decomp-repair rule `member_address_four_fences`
  (RetroReversing/decomp-repair#4993) makes the loops from the plain `slot = &self->m84;`.

Failed experiments that would otherwise be repeated:

Fencing only the pointer's load (`do { h = *p; } while (0)`), the resolve as a whole, or the last call (no change or
worse); the address local passed to an inline without the loops (50); reusing the handle variable for the first
random result (no change). `prove_chain --families all` from the 50 source found no improving child of 230.

What is controlled evidence and what is one function:

One function. The loops are scaffolding: the original source is unknown.
