---
title: thumb compare tree with duplicated tails is a switch setting a local
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: observation
date: 2026-12-23
---

A 42-instruction GBA animation-state advance: `switch` on a byte member with three cases that only choose a value, a
default that reports an error and loops forever, then an inline "set animation" (`m8 = n; m9 = 0; mB = 0; mC &= 0xF7;`)
and a callback store.

m2c reads the compare tree as nested `if`s and copies the store tail into all three arms (draft 1365; no library family
improved it to 0). Write it as `switch (o->anim->m8) { case 0x33: n = 0x34; break; ... default: f(); for (;;) {} }`
followed by the tail once, with the tail's stores through a typed local pointer (`Anim *a = o->anim; a->m8 = n; ...`),
for example a `static inline` setter. That is exact at the first compile.

Measured steps from the draft: decomp-repair rule `arm_compare_tree_duplicate_tail_default_loop_switch` (#4951) gives
245, then `inferred_record_layout` 0.

What mattered, one function:

- stores through `o->anim->m8` with no local pointer: 815;
- `M2C_FIELD` stores after the switch with `switch (temp)`: 1010, with `switch (expression)`: 245;
- typed member stores with `switch (temp)`: 765. The switch on the expression and the typed stores are both needed.
