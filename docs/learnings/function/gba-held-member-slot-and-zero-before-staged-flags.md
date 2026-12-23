---
title: A released handle written back through its held address, and a zero held before the staged flags (GBA)
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

A 48-instruction object release, old_agbcc `-mthumb-interwork -O2`: the target computes the address of a handle
member once into a saved register, resolves the handle, later stores 0 back through that register, then sets two
flag bits around a zero store whose register is loaded before the first constant.

The source change, and the measured result before and after (scores, the judge used):

The app's judge-worker. A typed rewrite with `h = obj->handle; ... obj->handle = 0;`, a resolve helper and
`flags |= 4; state = 0; flags |= 8;`: 820. `u16 **slot = &obj->handle; h = *slot; ... *slot = 0;`: 210. Then
`s32 zero = 0; u8 f = 4; f |= flags; state = zero; f |= 8; flags = f;`: 0. decomp-repair
`thumb_member_read_through_slot_local` and `thumb_or_chain_held_zero_local` make both edits (#5116).

Failed experiments that would otherwise be repeated:

The held zero without the slot: 610. The staged flags with a literal 0 store: 80 or more. The m2c draft (1305) got
no improvement from `prove_chain.py --families all`.

What is controlled evidence and what is one function:

One function. The one-shot loop round the base load was not needed for it (0 without).
