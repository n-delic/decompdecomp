---
title: IDO -O1, $ra saved in a function with no jal is a dead call, and an if kept with an empty body needs 'x && 0' inside
kind: finding
compiler: ido-7.1 -g3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

- A 12-instruction N64 function: a 0x18 frame, `sw $ra`, the argument stored home, a global compared with 1
  (`bne; nop`), and both ways reach the epilogue. No `jal`. m2c writes `if (mode == 1) { }`.

The source change, and the measured result before and after (scores, the judge used), at `-g3 -O1 -mips1`:

| Body | Score |
|---|---|
| `if (mode == 1) { }` (also with `return;`, a `volatile` global, or a one-case `switch`) | 910 |
| `if (mode == 1) { if (0) f(arg0); }`, or `while (0)`, `for (;0;)`, `switch (0)`, `return; f(arg0);` | 500 |
| `if (mode == 1 && 0) f(arg0);` | 500 |
| `if (mode == 1) { if (0 && arg0 != 0) f(arg0); }` | 500 |
| `switch (mode) { case 1: if (0) f(arg0); break; }` | 200 |
| `if (mode == 1) { if (arg0 != 0 && 0) f(arg0); }` | 0 |
| `if (mode == 1) { a: if (0) f(arg0); }` | 0 |

- The app's judge confirmed the `arg0 != 0 && 0` row. IDO 5.3 gives 0 for it too.
- A call that is never emitted still gives the frame and `sw $ra`. The outer test is kept only when its body holds
  something not dropped as empty: a run-time test joined to a false constant, or a label.

What is controlled evidence and what is one function:

- One function. The callee's name and the inner test cannot be read from the target, so both are invented: a debug call
  switched off by a constant is a guess at the source, not evidence of it. Why `&& 0` survives is a hypothesis (the
  front end folds `if (0)` early and the `&&` later).

Repair: on the decomp-repair list (a rule cannot say "the target has no `jal`").

Beside it: `if (v == 6 || v == 7 || v == 10) { return 1; }` with the value compared in `$a1`, not a `$t` register, is a
`switch` (20 -> 0 on a 17-instruction predicate; decomp-repair rule `equality_or_return_switch`).
