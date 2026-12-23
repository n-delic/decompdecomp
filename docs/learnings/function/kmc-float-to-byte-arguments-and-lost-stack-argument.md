---
title: A float blend passed as u8 arguments is the prototype's own conversion, and m2c lost the stack argument
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

A 368-instruction N64 colour blend, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`. One arm lerps two 8-byte rows of a
table by a float fraction (`t = G; u = 1.0f - t;`) and passes the eight results to a setter of five parameters
(`void f(s32, u8, u8, u8, u8)`, matched) as two calls of four bytes each; the other arm passes a table row's bytes
directly. Each byte in the target is GCC's inline float-to-unsigned conversion (`c.le.s` against 2^31, two `trunc.w.s`,
`lui 0x8000; or` in one arm), then `andi 0xFF` in the next conversion's branch slot, the fourth stored at `0x10($sp)`.
Each field reloads both row indices: cse stops at each conversion's join, so nothing is wrong there.

The source change, and the measured result before and after (scores, the judge used):

Written plainly, with the callee's real prototype and each argument the blend expression itself
(`f(0, T[i].m0 * t + T[j].m0 * u, ...)`), it was exact at the first compile (saved best 9200 -> 0, app judge). The
prototype's `u8` parameters give the conversion and the mask in the target's order.

From the saved best, the steps one by one (isolated judge, the app's own):
- the conversion spelled as a ternary macro `((x >= 2.1474836e9f) ? ((s32)(x - 2.1474836e9f) | 0x80000000) : (s32)(x))`
  becomes `(u32)(x)`: 9200 -> 6470 (decomp-repair rule `float_unsigned_ternary_cast`);
- the eighth byte, left by m2c as a discarded statement before the second call, folded in as its fifth argument:
  6470 -> 3235 (rule `discarded_value_stack_argument`); the other arm's call given its row's `m7` too: 1950 (masked)
  or 2405 (from 3235), on the repair list (the value is the target's `lbu %lo(T + 7)`);
- the masked conversion locals written into the call arguments (`f(0, (u32)(x) & 0xFF, ...)`): 1950 -> 550 -> 0, which
  the library already finds (`unsigned_conversion_width`, then `narrow_widening` twice, prove_chain).

Failed experiments that would otherwise be repeated:

The callee's full prototype alone changes nothing (same score as the unprototyped one) while the masks are separate
statements; masking after all four conversions (`a1 = F(..); ...; f(0, a1 & 0xFF, ...)`) leaves every `andi` out of
its branch slot (1950).

What is controlled evidence and what is one function:

One function. The step scores are each measured from the saved best with the app's judge; the plain rewrite is the
match the app recorded.
