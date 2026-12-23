---
title: A clamp written on one line keeps its float literal in the loop; one variable for a flag and a later index (KMC GCC 2.7.2 -O2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: controlled
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

A 265-instruction function in an N64 racing game (KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2`, the project's
profile, unchanged) that updates each player's slot object once a frame. It computes a mode from the play mode
and a byte flag (`-999` or `0`), then, for each player, either resets the object or turns its entries by an angle
made from the player's speed (`|v * 1.15 * 0.001|`, clamped to `10.0f`), rotating table points through
`cosineF`/`sinf`, a 3x3 matrix and `+ m[2][k] * 3200.0f`. The target keeps `0.0f` and `3200.0f` in `$f26`/`$f24`
across the loop but loads `10.0f` again each pass (`lui $at, 0x4120; mtc1 $at, $f0` before `c.lt.s`). It saves
`$f20..$f26` only, in a 0x90 frame. The mode and the inner loop's table index `D_8009A264[j]` are both in `$s0`.

The saved best (11034) was m2c's draft with untyped globals (`M2C_UNK`, word loads multiplied as floats).

The source change, and the measured result before and after (scores, the judge used):

Judged with the app's standalone judge (`fast_judge.py`, scoring version 2), from a typed rewrite in the matched
sibling's types (`Vec3f D_8009A234[]`, `Mtx43 gTransformMatrix[]`, `SlotObjX`, a 0x8B4-byte record for the speed):

| state | score |
|---|---|
| typed rewrite, mode as `if (pm == 9 \|\| .. \|\| pm == 0) { m = 0; if (F == 0) { m = -999; } } else { m = -999; }` | 2862 |
| the mode as one test, `if (!(pm == 9 \|\| pm == 10 \|\| pm == 3 \|\| pm == 0) \|\| F == 0) { m = -999; } else { m = 0; }` | 1527 |
| the table index read into the mode's variable (`m = D_8009A264[j];`, no `k`) | 1152 |
| `a[2] = T[m].z;` in both arms of the mirror test, not after the join | 612 |
| the clamp on one line, `if (speed > 10.0f) speed = 10.0f;` | **0** |

The last step alone: of the five one-statement `if`s written on one line (null test, flag test, `abs`, clamp,
mirror), only the clamp changes anything (612 -> 0); each other one alone stays 612.

Why, from `passes.py`'s loop dump (`-dL`) of the 612 and the 0 source, nothing else changed: the outer loop has 194
real insns, and `10.0f` is pseudo 129. Braced, it is `regno 129 (life 4), move-insn savings 1  moved`; on one line,
`regno 129 (life 3), move-insn savings 1 not desirable`. loop.c counts the lifetime in luids, which line-number notes
take too: the braced body puts a note between the compare and the assignment. With `threshold * savings * lifetime
>= insn_count` that one luid is the whole decision (see
docs/learnings/function/kmc-loop-select-test-arms-and-base-inline-threshold.md for the threshold). Moved, the
constant took `$f28`, an extra `sdc1`/`ldc1` and an 8-byte larger frame.

The mode and the index sharing `$s0`: the next pass tests the variable against `-999` again, so after the inner
loop it holds the last index. That is the original program's (harmless) reuse of one variable, and no allocation
change merges two locals that way.

What the library finds (`prove_chain.py`): from 612, `if_body_unbrace` gives 0 at once. From 1527 with the families
named, `join_store_into_leaves` (852), `if_body_unbrace` (240) and `dead_flag_local_reuse` (0); a capped
`--families all` run instead took `call_weight_ladder` (185) and spent its 400 judged variants. The mode test as m2c
writes it, `if (A || (m = -999, B)) { m = 0; if (F == 0) { m = -999; } }`, scores 600 in otherwise exact C; the library
stalled at 300 there (a `do { } while (0)` scaffold), and decomp-repair rule `comma_default_override_or_guard`
(#4775) now writes it as the one test (600 -> 0).

Failed experiments that would otherwise be repeated:

- The clamp spelled `speed = (speed > 10.0f) ? 10.0f : speed;` (1032), `if (10.0f < speed)` (612), integer
  literals (612), double literals (1300), `speed *= 9.0f;` as a statement (632): the line layout is what matters.
- The mode with the defaults first (`m = -999; if (..) { m = 0; if (!F) .. }`): 3037.

What is controlled evidence and what is one function:

The one-line clamp is controlled: one edit, scored alone and with the others, and the loop dump shows the lifetime
that decides it. The other edits are one function's measured steps.
