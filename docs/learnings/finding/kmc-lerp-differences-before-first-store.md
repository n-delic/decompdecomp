---
title: Lerp differences read into f32 locals before the first store through a pointer
kind: finding
compiler: KMC GCC 2.7.2 -O2
evidence: verified
date: 2026-12-23
---

A 219-instruction ribbon-strip emitter (KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2 -g`): twelve floats copied into a
stack array of four points, then six `p->x = a.x + (b.x - a.x) * t;` stores through a record pointer.

Written in place, each `sub.s` follows the previous `swc1` and reloads its operands from the stack (the store through
the pointer may alias them): the frame is smaller and fewer saved float registers (`sdc1`) are used than the target's.
Reading all six differences into `f32` locals before the first store gives the target's shape: 3807 -> 0 on the
otherwise finished source, and 5502 -> 2240 on the first typed rewrite (the app's judge and `fast_judge.py`).
decomp-repair rule `float_lerp_run_differences_first` writes it.

Holding the points' differences in a `Vec3` array instead of scalar locals did not help (5259).

Also in this function: `s16` parameters were really `s32` (75 -> 0, `narrow_parameter_web_widening`), and the record
pointer was `(T *)(index * sizeof(T) + (s32) base)` (`pointer_slot_base_local`).

One function; not tried on another compiler.
