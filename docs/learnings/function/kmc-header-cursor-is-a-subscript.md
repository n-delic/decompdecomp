---
title: A cursor stepped in a for header beside a step variable was a subscript (KMC GCC 2.7.2 -g)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: observation
date: 2026-12-22
---

A 74-instruction N64 initialiser of two tables: each loop steps a value from 4 (or 0x10) to 0x200 and stores one
halfword per step. The saved C walked a cursor in the `for` header (`for (a1 = 4, p = &G; a1 < 0x201; a1 += 4, p++)`).
The target sets the cursor after the loop's hoisted constants (`li $a1; li $a3; li $t0; lui $a2; addiu $a2`); ours set
it before them.

The source change: a counter from 0 beside the step variable and a subscript, `for (i = 0, a1 = 4; ...; a1 += 4, i++)`
with `G[i] = ...;`. loop.c strength-reduces the subscript into the cursor and emits its start after the hoisted
constants. Judged by the app: 890 at the function's own `-O2`, 370 with `-g` added, 0 with `-g` and the subscript.
The subscript without `-g` is 520. The cursor may stay as a local set at the body's head (`p = &(&G)[i];`, 0 too).

Failed: every library family and `prove_chain.py --families all` from the 370 seed (308 children, none better).
decomp-repair rule `for_header_cursor_own_counter`. One function; the rule's shape is what was controlled.
