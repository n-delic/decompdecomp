---
title: IDO -O1 near-miss with a never-read trailing parameter - it was fitted to the profile without -g3; drop it with -g3
kind: function
compiler: ido-7.1 -O1
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

- Two functions of an N64 game, a 98-instruction position smoother and a 105-instruction traced field setter, both
  saved at 420 under `ido-7.1 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul`. Each saved C had a last parameter
  the body never reads (`f32 unused_parameter`), added by a search.
- With `-g3` added, the saved C scored 130. The only instruction difference was one extra store in the prologue, the
  home of that parameter (`sw $a2, 0x28($sp)` or `sw $a2, 0x20($sp)`); the target stores only `$a0` and `$a1`.

The change:

- `void f(void *arg0, void *arg1, f32 unused_parameter)` -> `void f(void *arg0, void *arg1)`, with `-g3` added to the
  function's own flags. decomp-repair's `unused_parameter_drop` makes that edit.

Measured result (score before -> after, and which judge), the same for both functions:

| | without `-g3` | with `-g3` |
| --- | --- | --- |
| with the unread parameter | 420 | 130 |
| without it | 520 | 0 |

- The 0s are exact `compiler_experiments` trials, applied to each function only; the app records both as matched. The other
  scores are the isolated judge's, and the app gave 520 too. `prove_chain.py --families unused_parameter_drop` with
  the `-g3` flags goes 130 -> 0 in one step.

What to take from it:

- Under the wrong profile the correct C scores worse (520 against 420), so a search keeps the invented parameter. After
  a profile change, retest removing such additions before anything else: a home store the target lacks names the parameter.
- Neither step is found alone from 420: `-g3` with the saved C is 130 and the drop without `-g3` is 520. See
  docs/learnings/finding/ido-g3-keeps-codegen-order.md for how to recognise `-g3`.
