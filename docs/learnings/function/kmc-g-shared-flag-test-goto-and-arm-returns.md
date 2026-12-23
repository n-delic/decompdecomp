---
title: Two arms sharing one flag-test tail by goto, with returns inside the else arms (KMC GCC 2.7.2 -g)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-23
---

A 107-instruction N64 targeting check: a `&&` guard, then `if (d > -20.0f)` and `else` arms that each call a range
test, tick a timer in an inner `else`, and return `(flags & 0x80) != 0` behind their own float threshold. Saved best
1435 (1085 once `-g` is added).

The source change, and the measured result (exact judge), from a typed rewrite (1450 under `-g`): all three of

- the guard form `if (!(A && B && C)) { return 0; }` (decomp-repair rule `and_body_guard_return`, #4806);
- `return 0;` written inside each inner `else` after the timer store, though the function ends `return 0;` anyway;
- the first arm's flag return replaced by `goto flagged;` into the second arm, written
  `flagged: if (flags & 0x80) { return 1; } return 0;` (or `f = flags & 0x80; return f != 0;`).

Alone and in pairs: guard 1390, returns 1230, goto 420, goto+guard 220, goto+returns 200, all three 0.

Failed experiments: `return (flags & 0x80) != 0;` at the label compiles to `srl`/`andi` (410 with the other two
edits applied to it); identical flag returns in both arms with no goto are cross-jumped from the `c.le.s` on (620 at
best); guard-and-fall-to-a-common-flag-test forms stay at 980 or worse.

What is controlled evidence and what is one function: one function, measured with the judge.
