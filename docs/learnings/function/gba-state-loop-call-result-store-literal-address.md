---
title: a switch whose arms store a call's result to one halfword needs a literal address (old_agbcc)
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

A 218-instruction main state loop of a GBA game under `old_agbcc -mthumb-interwork -O2`: a `for (;;)` around a
ten-entry jump table (`mov pc, r0`) on a `u16` state, where most arms are `bl next; b store` into one shared
`ldr r1, =0x03000B32; strh r0, [r1]`. No machine draft (the table and arms are listed as `.byte` rows); written from
the disassembled target.

The source change, and the measured result before and after (scores, the judge used):

- `extern u16 D_03000B32; D_03000B32 = f();` scores 6275 on the app's judge: the address is taken before the call into
  a saved register, so the arms' stores differ and do not cross-jump.
- `#define D_03000B32 (*(u16 *)0x03000B32)` scores 0: the address is loaded after the call. Declaring the callees to
  return `u16` also scores 0 with the extern; with one callee left `s32` it stays at 3540.
- decomp-repair rule `thumb_address_named_scalar_literal` (#4966) makes the first edit: the all-sites child and the one
  site of the state variable both score 0 from the 6275 source (checked with a prebuilt binary).

Also in the same session, both exact on the app's judge from disassembly: an initializer with a jump table over 40
kinds that writes a bit field (`movs #9; negs` mask) before the resource handle (a `static inline` setter for the
handle's last byte loads the value before the pointer), and a selector whose `cmp rN, #0xF` table starts at 0 although
the lowest written case is 2, so `case 0: case 1:` sit on `default:` (5875 without them, 0 with them).

Failed experiments that would otherwise be repeated:

`volatile` on the extern stays at 6275. `prove_chain.py --families all` stops at 1170 from the extern source (its
first 400 variants).

What is controlled evidence and what is one function:

One function for the address form. Why the two forms differ inside the compiler is not traced (hypothesis: a symbol's
address is a separate pseudo expanded before the call).
