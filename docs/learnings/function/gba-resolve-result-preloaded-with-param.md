---
title: a handle-resolve result preloaded with the parameter (old_agbcc)
kind: function
compiler: agbcc old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:
A 44-instruction object state: resolve a heap handle through a `static inline` helper, set a sprite's animation,
call a function with the resolved pointer and a ROM byte, store the next state callback. The target puts the
resolved pointer in `r1` and copies it to `r0` before the sprite stores.

The source change, and the measured result before and after (scores, the judge used):
Typed draft 445. `p = (u16 *)obj; p = resolve_entry(&slot, &base);` (a dead store, the value is overwritten at once)
10. Then the dead bit 16 test in the helper (`if ((u32)e & 0x10000) e = 0;`), 0. Now rules
`thumb_resolve_result_preloaded_with_param` and `thumb_handle_resolve_bit16_guard` (decomp-repair #4939).

Failed experiments that would otherwise be repeated:
Fences, comma operators, wrapper inlines and a second result local all stayed at 635 (no preload).
The library's families on the draft stopped at 625.

What is controlled evidence and what is one function:
One function; a judged match.
