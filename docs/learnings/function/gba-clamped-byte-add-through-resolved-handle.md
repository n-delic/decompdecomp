---
title: gba clamped byte add through resolved handle
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:
A 26-instruction GBA function: resolve a fixed-slot handle, add its argument to a byte field of the object, clamp
to 100, store it, and pass the stored byte to a call. old_agbcc -mthumb-interwork -O2. The target leaves the
argument in r0 and holds the handle in r2 and the base in r1 from the address loads on.

The source change, and the measured result before and after (scores, the judge used):
m2c's draft scored 795; a typed rewrite with an inline resolve 405. Writing each address and then its value in the
same u32 local (`p = (u32)&SLOT; base = (u32)&D; p = *(u32 *)p; base = *(u32 *)base;`) keeps the argument in r0;
reusing `base` for the field's address and keeping the sum in the argument gives 10. The last two rows (the offset
loaded into a third register) need both the dead `if (p & 0x10000) base = 0;` (alone 65) and the code after the
resolve in `do { } while (0)` (alone 10): 0 on the app's judge. Rules thumb_resolve_clamped_byte_add_shared_locals
(the draft, 795 -> 0) and thumb_handle_resolve_guard_fenced_tail (10 -> 0), decomp-repair #4923.

Failed experiments that would otherwise be repeated:
An inline resolve helper in every spelling, `u16 *` handle locals, -O1, -fno-cse-skip-blocks and `-g` did not
move the argument or the registers.

What is controlled evidence and what is one function:
One function; the scores are from the standalone judge and the app's.
