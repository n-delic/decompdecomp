---
title: A colour lerp from register-held RGBA unions into a bitfield record, and a pool offset reduced from its counter (KMC GCC 2.7.2 -O2)
kind: function
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

A 324-instruction N64 particle-pool update (KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`). It walks 50 records of 0x28 bytes behind
an active flag and a free-count guard, ages each record and frees it, or moves it and writes three vertices of an effect record
(stride 0x14 from +8) with a colour faded between two constants. In the target:
- both colour words are built with `lui; ori` inside the loop body;
- the shifted channels are read as `srl; andi 0x80` / `andi 0xF0` / `andi 0x30` / `andi 0x20`, where combine narrowed `& 0xFF` to the
  constant's known bits, while the low channel keeps `andi 0xFF`;
- the channel differences are converted with `cvt.s.w`, so they are signed;
- each result is compared with 2^31 (a float to `u32` conversion) and inserted into an uninitialised word with `and`/`or` masks, then
  stored with one `sw` per vertex.

m2c's draft (19302) spells all of that as shifts and masks of the literal words, `!(f >= 2.1474836e9f)` branch pairs and one long
`(s0 & 0xFFFFFF) | (a0 << 24) ...` chain.

The source change, and the measured result before and after (scores, the judge used):

fast_judge, the app's judge, in order:
- typed records, lerps over `u32 r : 8` bit-field records for both ends: 21871. Unsigned bit-fields promote to `unsigned int` here, so the
  int-to-float conversions take the double path (`cvt.d.w`, `add.d`).
- channels as `(u8) (word >> s)` of `u32` words: 2552.
- the decremented lifetime kept in a local, `life = p->lifetime - dt; p->lifetime = life; if (life <= 0.0f)`: 1790.
- the frame-delta global read `volatile` (the target loads it again for every product): 990.
- the two ends as a register-sized union, `typedef union { u32 word; struct { u8 r, g, b, a; } c; } RGBA;`, set with `x.word = K;`:
  390. This alone gives the narrowed masks.
- `to.word` assigned before `from.word` (the target's `$a3`/`$a2`): 305.
- the result as `typedef struct { u32 r : 8; u32 g : 8; u32 b : 8; u32 a : 8; } Color;` with `c.g = (u32) (from.c.g + (f32) (to.c.g - from.c.g) * t);`
  per channel, stored whole (`v->color = c;`): part of every step above.
- the byte offset into the pool as the counter's product at the top of the body, `off = i * 0x28;` (no `off = 0`, no `off += 0x28`): 0.
  loop.c reduces the product, so its zero start comes after the hoisted constants, as in the target (`... mtc1 $at, $f24; move $s1, $zero;
  mtc1 $zero, $f28`). The hand-stepped offset puts it before them, and the scheduler then also moves the hoisted 0x80000000 down.

decomp-repair's `do_while_stepped_offset_product` makes the last step. Its guarded sites needed one extension for a body that ends in
nested closing braces (decomp-repair #4970). The colour step went on the repair list (a whole-block analysis, not a regex).

Failed experiments that would otherwise be repeated:

- The channels as `s32` words with explicit `& 0xFF` masks: 2160. Three spellings compiled to identical instructions; only the union
  narrows the masks.
- The pool walked by index (`(&pool)[i * 0x28]` or a record array subscript): 815. cse then shares the two pool addresses, which the
  target computes separately (`lbu %lo(pool)(off + %hi)` for the flag, `addiu` then `addu` for the record pointer).
- `i = 0;` moved inside the free-count guard fixes the counter's saved register from the hand-stepped offset (305 -> 120, the two pseudos'
  allocation priorities were 0.0583 against 0.0584). It is not needed once the offset is the counter's product, which gives 0 from 305 by
  itself.

What is controlled evidence and what is one function:

One function, matched in the app (byte-identical, 324 instructions). The mask narrowing (the union) and the giv ordering of the offset's
start were each checked with the variants above under the same profile. The bit-field promotion to `unsigned int` was observed here once.
