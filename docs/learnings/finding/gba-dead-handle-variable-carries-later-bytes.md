---
title: A dead heap handle variable goes on carrying later bytes
kind: finding
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

A 60-instruction GBA animation release, old_agbcc -mthumb-interwork -O2: resolve the handle in `o->m84`, copy the
result (`p = (Ent *)e;`), reset the animation when the raw handle was not null, set two flag bits and clear a word.
The target reads the first fields through the handle's register (r2) and the later ones through the copy (r3), and
loads the last flag byte into r2 again.

The source change, and the measured result before and after (scores, the judge used):

The app's judge. Typed records with bitfields: 630 (copy and handle in the wrong registers). Staging the animation
compare through the dead handle (`e = (u16 *)(u32)s->m8; if ((u32)e != 8)`): 160. Also writing the zero local through
it (`e = 0; ... o->m20 = (s32)e;`): 20. Instead reading the flag byte through it (`zero = 0; e = (u16 *)(u32)o->m0;
k = 4; k |= (u32)e; o->m20 = zero; o->m0 = k | 8;`, the two bitfields written as one byte): 0.

Failed experiments that would otherwise be repeated:

`do {} while (0)` around one member store reached 35 (handle and copy swapped) and no prove_chain family improved it.
Returning inline resolvers, more reuses with the bitfields kept, and where the base read sits did not reach 0.
The dead bit 16 test of the offset is worth 10.

What is controlled evidence and what is one function:

One function. The first two steps are decomp-repair's `thumb_dead_handle_carries_value` rule (#5055), checked on this
function and on C without the shape (no child). That the extra uses change the allocation order of the handle's pseudo
is a reading of the `-da` dumps, not of the compiler source (hypothesis).
