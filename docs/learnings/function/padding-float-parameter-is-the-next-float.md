---
title: padding float parameter is the next float
kind: function
compiler: SN GCC 2.8.1 -G0 -mips3 -O2 -mfp32
evidence: observation
date: 2026-12-24
---

What the function looked like: a 46-instruction N64 camera projection setter, `f(camera, fovy)`, calling libultra's
`guPerspective`. SN GCC 2.8.1 `-G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float`, per-function `-mfp32` (the target
uses even float registers only). The saved best declared `(void *, f32 unused_parameter, s32)` and passed the integer on
as `guPerspective`'s third argument (prototype `s32`), where the target does `mtc1 $a1, $f6` ... `mfc1 $a2, $f6`.

The source change: the second parameter is the float itself (`(void *, f32 fovy)`, as the matched caller passes it)
and the callee's third parameter is `f32`. With `-mfp32`: 200 -> 0. Under the function's old `-mfp64` profile the best
was 250. Removing the padding parameter alone does not help. decomp-repair rule `unused_slot_float_parameter`.

Failed experiments: `prove_chain.py` with `unused_parameter_drop`, `call_arity` and `passthrough_slot_exchange`
(`--combine 8`) stayed at 200.

What is controlled evidence and what is one function: one function. `signatures.py` had already reported that the
callers pass two parameters.
