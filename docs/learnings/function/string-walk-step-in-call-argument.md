---
title: A string walk's pointer step belongs in the call argument (*p++) at -O1
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O1
evidence: verified
date: 2026-12-05
---

What the function looked like and the exact compiler and flags:

A 49-instruction text-output helper in an N64 game: clear the current buffer byte, then either hand the buffer to a
flush routine or walk it as a NUL-terminated string, passing each byte (sign-extended: `lbu` into the argument, `lb` for
the loop test, `sll`/`sra` around the `jal`) to a character routine; then store a constant and append the argument byte.
`gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O1`; all seven matched neighbours that decide use -O1.

The source change, and the measured result before and after (scores, the judge used):

- The saved best was tuned under -O2 for 1,131 attempts (80; -O1 68 per `plain_best.py`'s levels line). Plain C under
  -O1 with a `char *` cursor, `for (p = buf; *p != 0; p++) { putc(*p); }`: 60, every row right except the cursor's
  `addiu` sitting after the `jal` instead of before it.
- `for (p = buf; *p != 0; ) { putc(*p++); }` (or `while (*p != 0) putc(*p++);`): 0, isolated judge and the app (applied
  per function with `suggest`). The increment is part of the argument expression, so expand emits it before the call.
- decomp-repair `call_arg_deref_postinc` folds a `for` step clause or a step statement after the call into `*p++`.

Failed experiments that would otherwise be repeated:

- `u8 c` held across the loop with `(s8) c` arguments and a `(s8) *p` test (m2c's shape): 483-683.
- `{ s8 c = *p; p++; putc(c); }`: 260 (an explicit local changes the allocation); `p++; putc(p[-1]);`: 1018.
- `prove_chain --families all` from the 60 source: none of 102 children improved.

What is controlled evidence and what is one function:

One function, exact in the app. The rule that a post-increment inside a call argument is emitted before the call is
how expand evaluates arguments (hypothesis for other levels; at -O2 loop.c may move the step).
