---
title: two equal switch arms stay apart when one has its NULL guard inverted (KMC GCC 2.7.2 -g)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: observation
date: 2026-12-23
---

A 156-instruction N64 model setup function: a `switch ((u32) kind)` whose arms 1 and 2 each load a model, clear two
slots, return early on NULL and copy a block. gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g. It is a look-alike (81%)
of an already matched function, adapted: smaller record, other strings, tables and one callee.

With both arms written `if (p == NULL) { state = 0; return; } tail; break;` jump2 cross-jumps the arms from the loader
call on, and the judge scores 1000 (8 instructions missing; the target has two loader calls). Writing one arm (or both)
as `if (p != NULL) { tail; break; } state = 0; return;` is exact (0). The other arm order of the same two spellings
(first arm `==`, second `!=`) stays at 1000. The library's `case_guard_arm_swap` finds the step (1000 -> 0).

Failed experiments: the twin's `name = ...; goto load;` shared block form, and `goto copy;` from one arm into the
other's tail, all compile like the two `==` guards (1000).

Evidence: measured with the app's judge on one function.
