---
title: target picker shared accumulator
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: observation
date: 2026-12-06
---

What the function (or case) looked like and the exact compiler and flags:

A 303-instruction N64 target picker (three loops over candidate lists, each scoring `K / max(dist, 1.0f)` and keeping
the best; the third loop scores `(w + (a - b) * 20 + (a - 5) * 10) / dist` with a weight `w` of 25 or 50). Saved best
4381 after 61 attempts under the project default (`-O2`, no `-g`). Its matched neighbours were all built with `-O2 -g`;
the same saved C scored 3516 there.

The source change, and the measured result before and after (scores, the judge used, all `fast_judge` under `-O2 -g`
unless said):

| step | score |
| --- | --- |
| saved best (m2c shape) | 3516 |
| clean rewrite from the target: `for` loops indexed by the counter, `if (n > 0) do {} while` as a `for`, the third loop `for (i = 0; ...)` (constants then hoist into `$f22/$f24/$f26`), `if (p != NULL) if (p != arg0)` for m2c's `(sp14 = p != arg0) != 0`, `vec3DistanceBetween` returning `f32`, the callee names the target's assembly shows | 570 |
| one variable for the weight and the result: `s = 25.0f; if (i == 0) s = 50.0f;` (also gives the other loops' quotient `$f4`) | 475 |
| the sum written in place: `s += A; s += B; s /= dist;` (`add.s $f4,$f4,$f2; add.s $f4,$f4,$f0; div.s $f4,$f4,$f6`) | 430 |
| the copy into the caller's record in the target's order (`5C, 10, 2C, 34, 14, 28, 18, 1C`, a move-one-line search) | 310 |
| `if (i == 0) { s = 50.0f; } else { s = 25.0f; }` instead of a default before the `if`: the mtc1 hazard `nop` then sits before the join label, so the `bnez` targets the next word | 0 |

Applied with a `compiler_experiments` trial (`-O2 -g`) and `suggest`; the app records it matched with that profile for
this function only. The two rows `lui/addiu` of `func_80125678` show as operand differences in the diff but are only
the relocation's rendering: they disappear from the score at the match.

The weight/result merge and the in-place steps are decomp-repair `sum_quotient_in_place` (families
`sum_quotient_shared_accumulator`, `sum_quotient_shared_variable`, `sum_quotient_in_place`); the last step was already
`default_expression_into_else` (default_else_repairs), which the library offered as soon as it was the remaining row.

Failed experiments that would otherwise be repeated:

- `func_80125678` as `(s32 *) 0x80125678`: the frame grew by 8 and the score rose to 1220.
- `s = (i == 0) ? 50.0f : 25.0f` and `if (i != 0) s = 25.0f; else s = 50.0f;`: 310 and 520.

What is controlled evidence and what is one function:

One function. The `-g` profile is the neighbours' (11 of 11). The nop/label placement of the if/else form is the
documented reason for the last step but was not traced through `final.c`.
