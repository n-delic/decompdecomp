---
title: SN 2.8.1 profile moves: goto-loop store ladder, float pool literals, frame arrays split around the used one
kind: finding
compiler: sn-n64-281 -G0 -mips3 -O2 (some -mfp32)
evidence: verified
date: 2026-12-14
---

What the function (or case) looked like and the exact compiler and flags:

Four functions of an N64 bowling game that the compiler map files under KMC GCC 2.7.2 were exact under SN64 GCC 2.8.1
(`sn-n64-281`), each moved per function with a `compiler_experiments` trial and `suggest`:
- a 52-instruction string insertion (`-G0 -mips3 -O2`): a backward goto loop shifting bytes up by one;
- a 72-instruction scene setup and a 81-instruction look-at camera (`-mfp32`): globals read with `lui $at; lwc1`;
- a 63-instruction cross-product accumulator (`-mfp32`).

The source change, and the measured result before and after (scores, the judge used, fast_judge under the SN profile):

- **Goto loop, counter and store pointer swapped (`$v1`/`$a0`), 40 -> 0.** The counter (8 refs) outranked the pointer
  (3 refs) in global allocation, and a goto loop adds no loop depth. Wrapping the store `*(u8 *)(p + 9) = v;` alone in
  five `do { } while (0)` scopes raised the pointer above it; depths 1 to 4 stayed at 40. decomp-repair
  `goto_store_weight_ladder` (depths 1 to 6) proposes it; its depth 5 and 6 children judge 0.
- **`lui $at; lwc1 %lo(D_X)($at)` where the candidate has `lui $v0; lwc1 %lo(D_X)($v0)`, 205 -> 0.** The `$at` form is
  GCC's own pool literal, so `D_X` is a float constant (`read_data`: `0x40490fdb` is `3.1415927f`, `0x3f800000` is
  `1.0f`). `float_literal_global` already gives this child (prove_chain through the app, which passes the pool words).
- **Only stack rows left (frame `0x138` vs `0x120`, the used matrix at `0x68` vs `0xd0`), 9 -> 0.** An unused
  `s32 spA[0x2A]` sat below the matrix. GCC lays arrays out in declaration order from the argument area up, so the bytes
  below the matrix are `0x68 - 0x28` and the rest of the frame lies above it: `s32 spA[16]; s32 sp68[16]; s32 spA_hi[32];`.
  decomp-repair `frame_array_resplit` reads both numbers from the rows. `frame_gap_scaffold` only adds one pad, which
  grows the frame but never moves the used array.
- **A `temp = *(f64 *)(p + 0x60)` read early, then `p[0x60] = a2[2] + temp`, 205 -> 0** as a plain `+=`:
  `arithmetic_operand_order` already reaches it.

Failed experiments that would otherwise be repeated:

- The goto loop: wrappers around the pointer's sets (1 to 5 deep), `for`/`while` forms (130, 860).
- A 105-instruction cross-product accumulator stays at 80 under SN 2.8.1 `-G0 -mips3 -O2` with the constant read once
  into a local before the six `+=` updates; every order of the first three updates, operand orders, scopes 1-3 deep
  around each statement and named product temporaries were no better (hand-off note on the function).
- Two of the batch were libgcc's `__udivdi3` and `__umoddi3` (a `__udivmoddi4` body): set aside as SDK, not matched.

What is controlled evidence and what is one function:

Each fix is one function's exact match; the families' children were judged 0 on those functions only.
