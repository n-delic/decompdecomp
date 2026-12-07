---
title: A Thumb rebase helper's result seeded with 0 takes its register before the block's address temporaries
kind: finding
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-05
---

What the function (or case) looked like and the exact compiler and flags:

A caller in a GBA game (`old_agbcc -mthumb-interwork -O2`) rebases a pointer read from work RAM only when it is not
null (the shape of [thumb-nullable-offset-helper](thumb-nullable-offset-helper.md)), then copies six words of its
argument and three words read through the rebased pointer (`o->fc = o->f0; ... o->f0 = e->m5c; ...`), every field
above the 124-byte Thumb load offset so each address is its own `mov rX, ip; adds rX, #K`. The saved best, already
the address helper of decomp-repair `nullable_offset_resolve`, scored 55: only registers differ. The target keeps the
rebased pointer in `r2` and the field addresses in `r5`, `r4`, `r3`; ours had the pointer in `r5` and the addresses in
`r2`, `r3`, `r4` (or `r4`, `r3`, `r2` without the earlier search's `do { } while (0)` around the first copy).

The source change, and the measured result before and after (scores, the judge used):

- Pinning the pointer to `r2` (diagnostic only, `register ... asm("r2")`, refused by the judge) gave the target's
  allocation everywhere else, so the question was what reserves `r2` before local-alloc colours the copies' address
  temporaries.
- The result local seeded before the call (`u16 *e = 0;` or `e = 0;` then `e = resolve_entry(...)`): 55 -> 10 under
  the app's judge. cse.c `make_regs_eqv` makes a copy's destination the canonical register only when it is referenced
  before the cse block (or after it) and outlives the source; the seed is that earlier reference, so the helper's
  result is copied into the local at the join instead of being substituted. flow then deletes the dead seed, the
  local lives in the join block alone (`REG_BASIC_BLOCK` >= 0, one death) and local-alloc gives it `r2` before the
  address temporaries, which are pushed to `r3`-`r5`; the helper's own pseudo takes `r2` too by its copy preference.
  Unseeded, the result is one global pseudo coloured by global.c after every local.
- With the helper's fence as well (`entry = (u16 *)(u32)*entry; if ((u32)entry & 0x10000) entry = 0; entry = ... + base;`)
  the last two rows (`ldrh r1, [r2]; adds r2, r1, r0`) go: 0, byte-identical in the app.

Failed experiments that would otherwise be repeated:

Without the fence, with the seed: `base + *entry`, a `u32 off` local, a `(u8 *)base` sum, a two-statement cast split,
`s32 base`, `!= 0`: all 10; a conditional expression 20; a `volatile u16` read of the offset 15. A plain copy of the
result into a second local (`v = e;`, or in a block) is folded by cse (95). A `Vec3` struct copy gives `ldmia`/`stmia`,
and an inline field-copy helper reads the fields off one base register: the game wrote each field.

What is controlled evidence and what is one function:

One function; the mechanism (seed -> canonical copy -> block-local pseudo) is read from cse.c, flow.c and
local-alloc.c in the agbcc source and checked with `-dl -dg` dumps. decomp-repair `nullable_offset_resolve` (RetroReversing/decomp-repair#2632) now offers
the seed (alone and with the fence, and each again with the caller's one-statement `do { } while (0)` fences opened:
the saved best's fence around the first copy, kept with the seed and the fence, scored 95) on an address helper
already in the source; before, only the m2c shape and value
helpers got the seeded child. The match keeps the fence, a test no `u16` offset can pass: scaffolding, not the game's C.
