---
title: a compound move-flag test behind a handle resolve needs the dead bit16 test in the helper (and the draft's parameter copy dropped)
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-23
---

A 64-instruction GBA object update: a handle resolved from a fixed slot against the heap base
(`ldr r0, =SLOT; ldr r1, =BASE; ldr r0, [r0]; ldr r1, [r1]; ...; ldrh r0, [r0]; adds r0, r0, r1`), then three words
tested with `||`, a flag bit, and a call with a stack argument. A project agbcc function judged by the app.

- m2c draft: 650. The library's families found nothing from it.
- Typed records with `static inline s32 resolve(s32 *slot, s32 *anchor)` (load `*slot`, then `*anchor`, then
  `p = *(u16 *)p + base`): 10, the offset in a third register (`ldrh r3, [r0]`).
- The dead test `if (p & 0x10000) p = 0;` between the load and the add in the helper: 0.

Decomp-repair rules: `thumb_handle_resolve_bit16_guard` now sees the helper (10 -> 0, #4937);
`thumb_draft_resolve_dead_test_macro` then `thumb_param_copy_compare_drop` reach 0 from the draft (650 -> 375 -> 0,
#4938). In the macro, loading the offset into a separate `v_` local before `p_` scored 870 where `p_` first is exact.

One function; the flag test stayed as m2c wrote it (`(flags << 0x1F) != 0`); a `u8 m29:1` bit-field gave `ands`.
