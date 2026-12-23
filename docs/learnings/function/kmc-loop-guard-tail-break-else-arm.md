---
title: a loop guard that leaves after a store, written as the else arm (KMC GCC 2.7.2 -O2 -g)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-23
---

A 229-instruction N64 effect loader whose five-step loader loop stops at the first missing name. The target has
`beql $v0, $zero, after_loop` with `sw $zero, 0x410($s1)` in the slot (the loop's strength-reduced pointer).

`if (!exists(name)) { x[i] = 0; break; } REST` left the store out of line with `addu; j; sw` and an indexed address.
`if (exists(name)) { REST } else { x[i] = 0; break; }` is exact: 905 -> 0 (the app's judge). The decomp-repair rule
`loop_guard_tail_break_else_arm` writes it.

The other steps were a typed record for the object, the taken-arm-first order of the other `if`/`else` pairs, the
missing `break`, and `-g` (empty slot after the final `jr $ra`; without it the best was 160).
