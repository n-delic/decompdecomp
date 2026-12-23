---
title: A dead bit test keeps a masked byte read in the variable that later holds zero
kind: finding
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-23
---

What the function looked like: a 34-instruction GBA animation setter: resolve a heap handle, `anim->flags &= 0xEF`,
set three animation bytes, `anim->flags &= 0xF7`, store a callback. The target reads the first byte into one register
and then puts the zero for the byte stores in the same one (`ldrb r3, [r2, #0x0C]; ands r1, r3; movs r3, #0x00`),
and the parameter stays in `r0` with no copy.

The source change, and the measured result (the app's judge):

- The byte read and the zero are one local, with a never-true test between the read and the mask:
  `t = anim->mC; if (t & 0x100) base = 0; base &= t; t = 0;`. Without it, cse/combine fold the load into the `ands`,
  the local has one life, local-alloc puts it in `r0`, and the parameter is copied to another register: 800. With
  it: 0. `t & 0x10000` is also exact; `(u8)t & 0x100` is folded early (60).
- The handle resolve needed the usual `p = *(u16 *)p; if (p & 0x10000) base = 0; p += base;` (without it 10), and
  one-shot `do {} while (0)` fences on a few statements to order global.c's allocation.
- The other variables are reused across lives as the registers show: the slot address local later holds the anim
  pointer and the second byte, the base local holds the mask and the anim pointer, the parameter holds `0xF7`.

Failed experiments that would otherwise be repeated: a `volatile` byte read, `u8`/`s8`/`s32` types for the zero local,
dead `t = 0` seeds before or inside the handle test (all the same code); typed-record and `resolve_entry` inline
rewrites stop at 690-835; `agbcc` and `-O1` are worse.

What is controlled evidence and what is one function: the dead test's effect is one function (800 -> 0 alone, checked
with decomp-repair rule `thumb_mask_operand_dead_test`). That cse drops the local without it is a reading of the
`-dl` dump ("used .. times, set 1 time, in one block"), not of the compiler source (hypothesis).
