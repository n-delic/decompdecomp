---
title: a GBA handle-resolve guard passes its owner as the callee's second argument
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: observation
date: 2026-12-23
---

A 22-instruction GBA function, `old_agbcc -mthumb-interwork -O2`: compare a member pointer with a word in ROM, and
if different resolve the 16-bit handle and pass it to a one-argument callee. The target copies the parameter to r1
(`adds r1, r0, #0`) before loading the ROM word's address into r0.

The source change, judged by the app's judge:

- `sub(resolve(o))` compiles without the copy (380); `sub(resolve(o), o)` keeps it (10). The callee ignores r1, so the
  program is the same.
- The helper is `static inline u8 *resolve(Obj *o)`: `u16 *p = o->m78; u8 *base = D_03000000;` then, under `if (p)`,
  `p = (u16 *)(u32)*p; if ((u32)p & 0x10000) p = 0;` and the base added (10 -> 0, decomp-repair
  `nullable_offset_resolve`). The bit-16 test never runs for a `u16`, but it gives the load p's own register.
- The m2c draft read the heap base as a byte (`extern u8`), a wrong program; it also passed `(arg0_in, arg0, var)`.

Failed: `*(u16 **)0x08022640` instead of a symbol (405 or 255); one-argument calls with every helper spelling (380);
a `u32` handle without the bit-16 test (10 or 30). Rules: decomp-repair `thumb_first_param_forwarded_second`,
`thumb_stale_r0_call_arguments`, `thumb_byte_base_read_as_word` (#4907). Controlled measurements on one function.
