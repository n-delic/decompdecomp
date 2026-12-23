---
title: A goto loop with the step in the else arm is no loop to agbcc: write the for with a break
kind: finding
compiler: old_agbcc -mthumb-interwork -O2
evidence: controlled
date: 2026-12-23
---

A 43-instruction GBA halfword compare of two 4-element runs, `old_agbcc -mthumb-interwork -O2`. m2c drafts the loop as
a label, a body that steps two pointers (`(s8 *) p += 2`), and `if (a != b) { r = X; } else { i += 1; if ((u32) i <= 3U)
goto loop; }`. The target enters the body through a `b` over the counter's step: a `for` loop with a `break`.

The source change, app's judge: `for (i = 0; (u32) i <= 3U; i++) { BODY if (a != b) { r = X; break; } }` with BODY kept
as drafted: 650 -> 0. `while` with the step at the end, and a plain `for (...) if (*p++ != *q++)`, are also exact.
The library's rule is `goto_else_step_loop_for_break`.

Failed experiments: the same `goto` loop with `*p++ != *q++` in place of the temporaries stays 650; `do { } while` is
1060; the indexed form `data[i] != buf[i]` is 840 (the target walks two pointers the source has to step itself).

Controlled: the loop rewrite alone on the untouched draft. The other variants are this one function.
