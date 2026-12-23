---
title: a negate-or-not float stored to an int local converts in each arm (KMC GCC 2.7.2)
kind: finding
compiler: gcc-2.7.2-kmc -O2 -g
evidence: observation
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags: an N64 state-machine updater (264
instructions) ending `if (kind == K) angle = -s->value; else angle = s->value; setRotation(node, angle);`, the callee
taking an integer. gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g.

The source change, and the measured result before and after (scores, the judge used): with `f32 angle` and `(s32) angle`
at the call, four register rows differed (the value and the truncation used each other's float register), 20 in the app's
judge. With `s32 angle` assigned in both arms and passed as is, 0. The library's call_into_arms also reaches 0 from the
f32 form.

Failed experiments that would otherwise be repeated: a ternary inside the call (120); reusing the function's other float
local (20).

What is controlled evidence and what is one function: one function; a controlled before/after on it.
