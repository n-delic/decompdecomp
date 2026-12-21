---
title: IDO 5.3 cfe commutes bare float/double literals to the right of mul.d/mul.s; comma expression (0, K) * expr keeps K first
kind: finding
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

`func_802B01E0` (52 instructions) in `aero-fighters-assaul` (N64), built with `ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712` (project default is `ido-7.1`, where the same C scored 175).
The function copies a 12-word table `D_80326630` onto the stack, computes `i = (s32)(((f64)(D_80340F1C * arg1 * D_80340F20) + 0.5) * -1.0)`, wraps `i` into `0..11`, and returns `t.v[i]`.
Under `ido-5.3`, 51 of 52 instructions matched (score **5**); the sole difference was `mul.d $f8, $f6, $f4` (`-1.0` first, sum second) in the target versus `mul.d $f8, $f4, $f6` in ours.

The source change, and the measured result before and after (scores, the judge used):

Writing `i = (s32)((0, -1.0) * ((f64)(D_80340F1C * arg1 * D_80340F20) + 0.5));` matched **5 -> 0** (app judge via `compiler_experiments` + `suggest`, verified `status=matched`, `best_score=0`).
Hypothesis (not confirmed in compiler source): IDO 5.3's `cfe` canonicalizes `LDC * expr` to `expr * LDC` when the left operand is a bare literal constant, but leaves a comma expression `(0, -1.0)` on the left before `uopt` folds it to `LDC -1.0` (matching the C output style of cfront / C++ inline expansion).
Added as JSON rule `ido_float_mul_literal_comma_pin` in `RetroReversing/decomp-repair`.

Failed experiments that would otherwise be repeated:

Under `ido-5.3`: `-1.0 * expr` (5), `expr * -1.0` (5), `-1.0f * expr` (5), `(-1) * expr` (5), `(1 ? -1.0 : 1.0) * expr` (5), `0.5 + (f64)(...)` (5), `-O3` (5), `-float` (5), `-(expr)` (`neg.d`, 510), `0.0 - expr` (`sub.d`, 305), `expr / -1.0` (`div.d`, 200), `f64 m = -1.0;` / `register f64 m = -1.0;` / `const f64 k = -1.0;` (9, enlarges frame to 0x40 and still emits `mul.d $f8, $f4, $f6`), `register f64 s = ...;` (289), `static const f64 k = -1.0;` (515), `-g3` (395), `arg1` reuse (440), `ido-7.1-ncc` (170).

What is controlled evidence and what is one function:

One function (`func_802B01E0`) matched in the app; `(0, -1.0)` is a comma-expression spelling (same value, zero extra locals or side effects) and is reported as such.
