---
title: A returned 1 & ~field through a resolved handle needs the mask in a local, a seeded result and a volatile read (GBA, old_agbcc)
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

A 20-instruction GBA leaf resolves a handle and returns bit 4 up of a byte, inverted and masked to one bit. The target
is `adds r1, r1, r0; adds r0, r1, #0; ldr r0, [r0, #0x18]; ldrb r0, [r0, #0xc]; lsrs r1, r0, #4; movs r0, #1;
bics r0, r1`. The saved best (415) loaded from the helper's register and ended `lsrs r0; mvns r0; movs r1, #1; ands`.

The source change, and the measured result before and after (scores, the app's judge):

415 -> 0 with all of these, each needed (score when taken out of the exact source):

- `int m = 1; ... return m & ~(flags >> 4);` instead of `return 1 & ~(...)` (410): gives `movs; bics`.
- `Obj *o = 0; o = resolve_entry(&SLOT, &BASE);` (705) and a volatile first read through `o` (705): the copy survives
  (see [thumb-seeded-resolve-volatile-read](thumb-seeded-resolve-volatile-read.md)).
- The helper's base read inside `do { base = *anchor; } while (0);` (725) and its dead `& 0x10000` test (10).

Failed experiments that would otherwise be repeated:

Bit-field spellings of the field (`u8 b0:4; u8 f:1;` gives `bics` but `lsls; lsrs`), `u8`/`u32` temporaries, casts and
`return ~x & 1` all stay at `mvns; ands` (415) or worse. Spellings of the helper (early returns, `goto`, copies,
`switch`, `do` wrappers; 224 variants) never made the copy without the seed and volatile read.

What is controlled evidence and what is one function:

One function. The seed, the volatile qualifier, the fence, the bit 16 test and the named mask are scaffolding: they
change nothing the program does. decomp-repair rule `arm_return_resolved_byte_and_not_mask`
(RetroReversing/decomp-repair#4984) makes the first three from the saved best in one child.
