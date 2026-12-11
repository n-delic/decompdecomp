---
title: Two hoisted float constants tied in global.c: one-shot scope on the zero's store
kind: finding
compiler: sn-n64-281 -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: verified
date: 2026-12-11
---

What the function (or case) looked like and the exact compiler and flags:
A 745-instruction N64 script interpreter in an overlay linked without its KSEG0 bit: a `for (;;)` command loop around
a 27-entry `switch`, float literals 2000.0f, 40.0f, 10.0f and 0.0f read in its arms and a distance test after the
switch. loop.c hoists all four into saved float registers. The function's own profile, unchanged.

The source change, and the measured result before and after (scores, the judge used):
App judge (`setup.py try`). Saved best 1450 (raw `*(f32 *)0x1020xx` pool reads, cases numbered one off the ROM's jump
table, three `do { } while (0)` fences around the post-switch test) -> 3355 with literal source (the app charges the
pool rows until the code is exact; the code differed only in 12 register rows): float literals inline, cases
renumbered to the table with cases 1 and 3 an own `s->flag = 1; break;` arm right after the arm whose tail they share
(cross-jumped into it; placed after the last case it was not merged), `next = ...; s->flag = 1;` order in one arm.
The 12 rows were 0.0f and 10.0f swapped between `$f22` and `$f23`. The `.lreg` dump: both pseudos 11 references,
live 1006 and 1004 insns; global.c's priority `floor_log2(refs) * refs / live * 10000` is truncated to an int, so
both were 328 and the tie went to the lower pseudo, 10.0f (read first, as a call argument). Wrapping the zero's one
store in a one-shot scope, `do { s->f40 = 0.0f; } while (0);`, adds one loop-depth reference (12: priority 358, below
2000.0f's 386) -> 0, byte-identical. decomp-repair family `zero_literal_store_scope` proposes that child.

Failed experiments that would otherwise be repeated:
- One `do { } while (0)` around the whole post-switch test (compare and store of the zero, two references): the zero
  rose to 13 references and also outranked 2000.0f (12 rows the other way).
- The same scope around the `!= 0.0f` call test in another arm: 9 rows.
- `f32 dist = 0.0f;`, `s->f40 = dist = 0.0f;`, `!r` for `r == 0.0f`, `0.0f != s->f40`, `s->f40 = 0;`, `r1`/`r2` at
  function scope, the loop as `do { } while (c->dur == 0xFE)`: no change.

What is controlled evidence and what is one function:
One function. The tie arithmetic is GCC 2.8's global.c and applies to any two hoisted constants with equal reference
counts over one loop; the one-shot scope is scaffolding (no natural spelling found), reported as such in the match.
