---
title: an argument register loaded too early or too late after a call is an argument the previous call was missing
kind: finding
compiler: sn-n64-272-0006 -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-21
---

What the case looked like: three small N64 functions with every instruction right and one instruction out of place just
after a call, in the setup of the next call. The profile was settled, and no spelling of the statement that holds the
moved instruction changed anything.

- Two (34 and 35 instructions, 60 and 70): `f(); if (...) { g(self, rand() % 3, 0); }`. The target has
  `move $a0, $s0` before the quotient's `sra`, ours has it after.
- One (24 instructions, 80): `h(self); self->vtable = V; self->x = k(-0x50, -0x20, 0, 0, 0);`. The target loads
  `$a0` and `$a1` before the vtable's `lui`, ours loads `$a1` after it.

The source change, and the measured result: the earlier call passes an argument m2c did not see, because the value was
still in its incoming register and nothing sets it.

- `f(self)` for `f()`: 60 -> 0 and 70 -> 0. The callee reads `$a0`.
- `h(self, arg1)`, with `arg1` a second parameter of the function itself: 80 -> 0. The callee hands `$a1` on untouched
  to a function that stores it; its own matched C declares one parameter, since it matched without the second.

How to read it in a target: look at the argument registers of the *next* call. One the previous call read is loaded at a
different point from one it did not. In the third case ours loaded `$a0` (which the call read) where the target does, and
only `$a1` was out of place, so `$a1` was the missing argument. Follow the callee's own calls when its C declares fewer
parameters: a pass-through at every level leaves no instruction anywhere until the last one stores the value.

decomp-repair already has the rewrites: `forwarded_call_contracts` and `argument_passthrough_to_callees`, exact in one
step from the saved C under this profile (`prove_chain.py --families all`).

Failed experiments that would otherwise be repeated: the remainder in place (`r %= 3`), as `r - r / 3 * 3`, inside a
`static inline` or with a copy of `self` (60 each); the constants in locals, `s16` prototypes, the store in a comma
expression and the same C through the C++ front end (80 each); `-mcpu`, `-mips2`, `-g` and `-O3` (no change).

What is controlled evidence and what is one function: three functions of one game. That the scheduler keeps the later
load behind the call that reads the register (an anti-dependence) is the explanation that predicted the third case, but
the dependence lists were not compared.
