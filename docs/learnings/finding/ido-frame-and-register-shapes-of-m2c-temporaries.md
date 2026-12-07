---
title: IDO 7.1: m2c's temporaries change the frame and the v0/v1 choice; six near-misses closed
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: controlled
date: 2026-12-07
---


What the function (or case) looked like and the exact compiler and flags:

Six near-misses (scores 8-10) in an N64 game built with IDO 7.1 (C++ through NCC, C equivalents match), all under the
flags above. Each was a frame or register-choice difference, not a code difference.

The source change, and the measured result before and after (scores, the judge used):

The app's judge measured every step (fast_judge, then compile_and_diff):
- A matrix setup function, 8 -> 0: a stack matrix written `s64[6]` became `f32[12]` and the vector above it `f32[4]`
  (sizes read from the target's stack gaps), then a float call's result held in a block-local temporary
  (`{ f32 t = f(); g(m, D * t, 0x7A); }`) gave `mul.s` the target's operand order. The permuter's
  `float_mul_global_array_factor` plus `dead_loop_length` already reach 0 from the saved best.
- A matrix-translation function, 9 -> 0: plain rewrite. The frame gaps (one word under the matrix, two above the floats)
  only came back with three unused `s32` locals. Used temporaries placed there took no slot. This is scaffolding, and
  the function's notes say so.
- A sound-setup function (six blocks of four calls), 9 -> 0: m2c's call-result temporaries, a reused `arg0 + K`
  temporary and the never-read `sp28 = t;` copies made the frame 0x50 against 0x30. Writing them all away matched.
  Inlining one at a time never helps. New decomp-repair family `straight_line_temp_flatten` (PR #2774).
- A counter bump, 10 -> 0: `t = (unsigned long long) (D + 1); D = t; if (t >= 5)` became `D = D + 1; if (D >= 5)`.
  Both edits are needed: forwarding with the cast kept scores 10, and dropping only the cast scores 30.
  `global_store_forward` refused because the value reads the global. Fixed in decomp-repair PR #2777.
- A controller-init function, 10 -> 0: `return D;` (a `u8` global) built the address and the value in `$v0`; the
  target puts the address in `$v1`. `u8 result; ... result = D; return result;` matched. New family
  `return_global_local` (PR #2783).
- A menu-drawing function, 10 -> 0: `update_rgba(0, 0xFF, 0, (s32) (x * 255.0f) & 0xFF)` converted straight into
  `$a3`. The target converts into `$v0` and masks into `$a3`: `alpha = x * 255.0f; update_rgba(..., alpha & 0xFF);`.
  New family `masked_conversion_argument_local` (PR #2783).

Failed experiments that would otherwise be repeated:

- `return D & 0xFF`, `return (u8)D`, a `u8` array extern, a comma return and an `s32` result local all left the
  `$v0`/`$v1` difference (10) or got worse. Only a `u8` local holding the read matched.
- For the alpha: a `u8` prototype parameter, a `(u8)` cast and a `u8` local all score 3260-3270. Only an `s32` local
  with the mask at the call (or an `(u8)` cast of it) matched.
- Unused-declaration removal alone (`temp_a1`) changes nothing: IDO gave no slot to never-mentioned locals there, but did
  give one to locals that are assigned and never read.

What is controlled evidence and what is one function:

Each item is one function, each step judged by the app. The new families were checked by running their child through
the same judge (every child scored 0). How broadly they apply is untested beyond these cases.
