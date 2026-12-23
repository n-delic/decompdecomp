---
title: a GBA death handler's resolve reads the handle first, then the base through a fenced anchor
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: observation
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

An 88-instruction GBA object handler: resolve a heap handle, one call, bit-field flag updates, a halfword timer
stored through a self copy, an animation set. old_agbcc -mthumb-interwork -O2. Saved best (m2c draft, permuted): 610.

The source change, and the measured result before and after (scores, the judge used):

A typed rewrite (bit-fields for the flag byte, a `static inline` resolve taking `u16 **slot, u32 *anchor`, the
matched siblings' `set_anim`) was 600. Then: `Obj *self = obj;` declared below the resolved local, 230; the byte
constant stored through a `u8` local (`{ u8 v = 3; D = v; }`), 20; the anchor read in `do { } while (0)` after the
handle, 10; `if (e & 0x10000) e = 0;` between the halfword load and `e += base`, 0 (the app's judge).

Failed experiments that would otherwise be repeated:

Reading the global directly instead of through the anchor parameter stays at 305 with or without the fence. Base
declared before the handle is 20 (the two loads in the other order). `do { } while (0)` around the handle read,
around both reads (depth 1-5) or around the `if` stays at 30.

What is controlled evidence and what is one function:

One function. The fence and the self copy placement are decomp-repair `thumb_resolve_base_load_fenced` and
`parameter_copy_below_resolved_local` (#4952); the dead bit 16 test was already `thumb_handle_resolve_bit16_guard`,
the byte constant `arm_global_literal_through_local` (newer than the app's pin).
