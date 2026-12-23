---
title: old_agbcc: an arm-local also set in the other arm becomes global and frees a low register
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: observation
date: 2026-12-23
---

An 81-instruction GBA table hit test, `old_agbcc -mthumb-interwork -O2`, the app's judge. The m2c-shaped best scored
100 (20 register rows) and `prove_chain --families all` found no improving child.

Five edits together matched (0). Each was needed: removing one from the matching source gave the score in brackets.

- The flag byte is copied into its own variable for the second arm's test, `temp = flags = p[1];` (35).
- The first variable is then reused for the later byte loads of `p[2]` in both arms (650). The target has the load
  and the copy in two registers, and the loaded one carries the later byte.
- One function-scope local instead of one in each arm for `p[3]` (630).
- The second arm's `x <= p[4]` written as `top = p[4]; if (x <= top)`, reusing the first arm's local (555). A local
  used in one block is given r0 or r1 by local-alloc; set in two blocks it is allocated by global-alloc, after the
  busier variables, and here the first arm's `top` moved from r1 to r6, which freed r1. The load is still merged
  into the compare, so the second arm's instructions don't change.
- The flag copy inside two one-shot loops (555).

Failed experiments: the two flag tests and the copy spelled with one variable or with direct `p[1]` reads (160 or
worse), a later store into the loaded variable to keep it the canonical one (650), declaration and load order grids
(no change).

One function, controlled by the removals above only. Repair request 1798040511-51ac.
