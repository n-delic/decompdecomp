---
title: An indexed word read inside a structure is the record's member array (agbcc)
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-23
---

A 28-instruction GBA loop passing each word of a member list to a callee. The target computes
`ldr r2, =K; adds r0, rBase, r2; adds r0, r0, rIndex; ldr r0, [r0]`: the constant is added to the
base first, the scaled index second.

The source change: `((Rec *) p)->items[i]`, with `struct { u8 pad[K]; s32 items[1]; }` and a `u8`
`for` counter, judged 0 (the app's judge). The saved m2c draft (byte pointer in a one-shot block,
`*temp` read as `u8`) scored 205; widening only the pointer to `s32 *` scored 10.

Failed spellings, all 10 to 210: every order of `K + i * 4 + (s32) p` (210 or 20; the best 10),
`((s32 *) ((u8 *) p + K))[i]` (210), `*(s32 *) ((u8 *) p + K + i * 4)` (210).

decomp-repair rule `thumb_indexed_word_record_member` (#4814) reaches 0 from the saved draft in one
child. Evidence is one function: no other function in the project has this shape.
