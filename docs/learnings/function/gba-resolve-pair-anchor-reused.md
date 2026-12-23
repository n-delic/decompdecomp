---
title: Two handle resolves sharing a heap base, the base reloaded into its address register (GBA, old_agbcc)
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

A 32-instruction GBA leaf resolves two handles against one heap base and sets bit 4 of a byte in each record. The
target loads both addresses before either value (`ldr r0, =SLOT; ldr r3, =BASE; ldr r0, [r0]; ldr r1, [r3]`), loads
each halfword offset into the pointer's own register (`ldrh r0, [r0]`), keeps the constant `0x10` in `r2` across the
second resolve, and reloads the base over its address (`ldr r3, [r3]`). The m2c draft as the autopilot had it scored 650.

The source change, and the measured result before and after (scores, the judge used):

Under the app's judge, the plain two-guard form scored 630 and the exact source 0. All of these are needed (score when
the one is taken out of the exact source):

- A bit-field store (`u8 b0:4; u8 flag:1;`, `o->flag = 1`) instead of `flags |= 0x10` (1610): it loads the constant
  before the byte, which is then shared by both stores.
- The offset read volatile, `(u32) *(volatile u16 *) e`, then `e + base` (20): it lands in the pointer's register.
- Both addresses in locals, the slot's set first (`s = &SLOT; a = &BASE; e = *s; b = *a;`) (10).
- The second base read into the address variable itself, `a = (u32 *) *a;`, then `(u32) e + (u32) a` (10).
- One `Obj *o` local set at both stores, the last store in `do { o->flag = 1; } while (0);` (35 without the wrapper).

Failed experiments that would otherwise be repeated:

Inline resolve helpers (value, address, early-return, `goto`, conditional forms, a fenced base read, a dead bit 16
test, a self-reassigned address parameter) stop at 10: the helper's address parameter is folded into one pseudo and
the second base value takes `r1`. `nullable_offset_resolve`'s forms alone gave 630 from the plain source (265 after
a greedy step over its children).

What is controlled evidence and what is one function:

One function. The volatile read, the reused address variable and the wrapper are scaffolding: they change nothing the
program does. decomp-repair rule `thumb_resolve_pair_anchor_reused` (RetroReversing/decomp-repair#4978) offers all of
them as one child from the two-guard form; it does not fire on the raw m2c draft.
