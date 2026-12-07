---
title: A symbol pick written as ?: moves a join label before a hazard nop under -g
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: observation
date: 2026-12-07
---

What the function (or case) looked like and the exact compiler and flags:

An 873-instruction actor-pair handler in an N64 game's slot-loaded code bank (KMC GCC 2.7.2,
`-G0 -mips3 -mgp32 -mfp32 -O2 -g`): two actors each test whether they face each other (an angle-wrap macro,
`while (a >= 6.283185f) a -= 6.283185f; while (a < 0.0f) a += 6.283185f;`, applied about twenty times), play a
distance sound, compute a quadrant `dir = (s32) (d / 1.5707963f)` when not facing, and pick an animation table by a
`u8` flag. The last remaining row was a branch target one word late: the `if (!aim1) { ... dir1 = d / 1.5707963f; }`
skip landed on the `lbu` after the hazard `nop` that follows `mfc1 $s5`, where the target's lands on the `nop`.

The source change, and the measured result before and after (scores, the judge used):

`tbl0 = D_80127980; if (far1) { tbl0 = D_80127990; }` written as `tbl0 = far1 ? D_80127990 : D_80127980;`
(fast_judge, the app's judge-worker; then compile_and_diff): 1510 -> 0. The instructions are identical; only where
the join label sits relative to the `nop` changes. Hypothesis (not checked in GAS's source): under `-g` the `if`
statement's line note (a `.stabn`) comes between the previous block's `mfc1` and the join label, and GAS flushes the
pending coprocessor-move hazard `nop` there, before the label; the `?:` is one expression with its note after the
label, so the `nop` is emitted after it. The same rewrite as `if (far1) tbl0 = ...; else tbl0 = ...;` also gave 0.

The rest of the match came from a plain rewrite of the target (from 9141/10641 under the same profile to 1516): the
wrap as a macro of two `while` loops, `u8` flags, `f32 aimActorAtTarget(...)` (the target reads `$f0` after it), the
sound call written once per arm with `1536.0f` and `5120.0f` arguments, the position as a `Vec3` struct copy, and the
two spilled `u8` flags declared in the target's slot order (1516 -> 1510). The tables have no relocation, but extern
arrays at their addresses link to the same bytes; raw-address macros (`((s32 *) 0x80127980)`) were worse (3357),
since cse then shares the constant's `lui`.

Failed experiments that would otherwise be repeated:

Without `-g` (3880: every `j` gets an unfilled slot); `dir1 = 3` as an `else` arm, a `(s32)` cast on the quotient,
and removing blank lines: all 1510.

What is controlled evidence and what is one function:

One function. decomp-repair `guarded_symbol_ternary` proposes the rewrite (`guarded_constant_ternary` takes only
numeric literals); run on the 1510 source it gives the 0 child.
