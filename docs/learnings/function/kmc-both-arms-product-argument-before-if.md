---
title: A product passed by the call in both arms is computed once before the if (KMC GCC 2.7.2 -g)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-23
---

A 131-instruction orbiting-pickup update in an N64 racing game: it ends with `setMatrixFromAngles` in both arms of an
`if`/`else`, and the target computes and truncates a cubed-sine argument above the branch.

From the recorded best (2623 under `-g`, the profile its neighbours use; 2743 under the function's old profile),
`(s32)(t * t * t * K)` written once into a local before the `if` scored 28 (decomp-repair
`identical_arm_product_argument`), then `branch_scalar_lifetime` and `symbol_address_local` reached 0.

The hand match used a typed record instead, with three edits under `-g`: the angle in a local reused by both sine
reads (943 to 428), the sine read before the first position store (428 to 8), and an unused 8-byte local for the
0x28 frame (8 to 0).

This is one function; the applied profile and exact source were confirmed by the app's judge.
