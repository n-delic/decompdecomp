---
title: aero fighters source repair batch2
kind: finding
compiler: ido 7.1 -O2 -mips2
evidence: observation
date: 2026-12-06
---

Five hand rewrites from a N64 game built with ido 7.1 `-O2 -mips2 -G 0`, now decomp-repair families (library v0.6.761):

- `call_arity_from_registers`: the a0..a3 writes before a `jal` say how many arguments the call has. An invented leading
  argument is dropped (func_803052CC 175 to 0); a constant set past the arguments is appended and an unprototyped `f()` callee
  becomes `f(s32, s32)` (func_802CFEC8 145 to 45; the remaining 45 is a different difference).
- `f64_local_narrowed_f32`: an `f64` local read only as `(f32) d` becomes `f32` (func_802F8B60 20 to 0).
- `float_cast_arms_hoist`: `v = (s32)(X)` in both arms of an if/else becomes an `f32` temp assigned in the arms and one cast
  after (func_802B0004 155 to 0).
- `copy_variable_call_argument`: after `A = B;` the call arguments equal to `B` use `A` (func_802AA674 60 to 0).
- `call_argument_temp_inline`: a temp used once as the next call's argument is inlined (func_802D9EB8 40 to 0).

Failed experiment: replacing `s32 f();` by the matched callee's own prototype (func_80205BBC) did not change the score (60 to 60):
the remaining difference there is register allocation ($v0 against $v1), so no family was kept. `(void)` as the prototype
does not compile with arguments in the call.

Evidence: one function each, judged with the app's judge from the saved best; not controlled regression tests.
