---
title: a printf-style formatter at -O1 without -g: m2c's 75305 to 0 by a plain rewrite, the countdown copy loop in its sentinel spelling
kind: function
compiler: KMC GCC 2.7.2 -O1 -G0 -mips3 -mgp32 -mfp32
evidence: verified
date: 2026-12-07
---

What the function looked like: an 808-instruction printf-style formatter in an N64 game (flags `-+0 #`, `*` width
and precision, `h`/`l`/`ll`/`L`, `d i o u x X p c s n e E f g G`, Shift-JIS lead bytes copied as pairs, a
`--limit == 0 ? flush(c) : *cursor++ = c` output macro). Signs of the profile: the prologue stores every saved
register before copying the parameters (no second scheduler) and the epilogue fills `jr $ra` with the stack
restore (no `-g`). Profile applied per function through a compiler trial: `-G0 -mips3 -mgp32 -mfp32 -O1`.

The source change, and the measured result (app judge, function's profile then the trial):
- m2c's draft 75305 under `-O2 -g`. A plain rewrite from the assembly (switches for the flag and conversion
  characters, `va_arg` as the KMC `stdarg.h` macro, block-local `decpt`/`sign` per float case): 8447 at `-O1 -g`.
- Spill slots follow declaration order: the three flag ints the target spills (signed, base, float) declared in
  the order of their slots, 0x2C/0x34/0x3C: with the next edits 5625.
- `if ((c = *fmt++) != '%')`, the assignment inside the test, gives the target's second `lb` of the same byte for the
  compare (a separate `c = *fmt++;` compares the `lbu` copy through `sll`/`sra`); same for `'*'` after `.` and `'l'`.
- The flag loop as `flagloop: c = *fmt++; switch (c) { case '-': ...; goto flagloop; }`: a `for (;;)` let loop.c
  hoist the `#` case's constant 1 out of the loop.
- `width * 10 + (c - '0')`, the float cases' shared `strlen` tail placed after the `g` case, a pointer copy `p = s`
  for the `e` case's two calls, and `if (isSigned) { if (v < 0) ... }` nested (fold turned `&&` into an `and` of
  set-on-compares): 2670 at `-O1 -g`, which dropped to its delay-slot rows without `-g`.
- The copy loop `while (len-- != 0)` written `while (--len != -1)`: 1510 -> 1 (decomp-repair
  `postdec_loop_sentinel` proposes both spellings).
- The score of 1 was the conversion jump table: `case 'u':` jumps straight to the integer code, so it is a label in
  front of it (the switch body runs to the end of the loop body): 0.

Failed experiments that would otherwise be repeated: `return n` moved after the loop with a `break` (7863: the loop
was rotated and the frame grew); `-O2` variants with `-fno-schedule-insns`/`-fno-schedule-insns2` (18807 and
worse for the same C); `width * 10 - '0' + c` (puts the -48 on `c`).

What is controlled evidence and what is one function: one function, verified exact by the app's judge. The
spill-slot order and the assignment-in-test reread are general KMC 2.7.2 behaviour seen here once.
