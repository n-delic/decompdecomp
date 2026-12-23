---
title: A float-rounded double read by the next statement through a float temp (KMC GCC 2.7.2)
kind: function
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-23
---

A 251-instruction N64 keyframe evaluator (Kochanek-Bartels / TCB spline): find the key pair for a time, copy the
key's nine floats when it is the last, lerp them when the next key is flagged linear, otherwise Hermite basis
values, tension/continuity/bias factors for both keys, the neighbours' time scales, and a nine-pass loop. Every
value is a double (`ldc1` constants 3.0, 1.0, 0.5; `$fs0..$fs5` saved). KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32
-O2`, the function's own profile.

The source changes, each judged with `fast_judge.py` and the last one by the app (match recorded):
- typed rewrite of m2c's draft (keys as 0x34-byte records, a `k1 = k0 + 1` pointer, `(f64)` products):
  9390 -> 1855;
- the basis values as doubles holding float-rounded values, `h2 = (f32) (s2 * 3.0 - s3 - s3);` (the target
  converts `h2` and `h4` before the scale branches, so they are not loop-hoisted conversions): 1565;
- on a source that reused the dead `s` for a scale (165): the linear branch's loop counted with the dead search
  index `i` (it sits in `$v1` all along): 135;
- `t -= t0; s = t / (f32) dt;` for `s = (t - t0) / (f32) dt;` (the difference lands in the parameter's
  register): 115;
- the lerp's product in a block local, `f64 delta = s * (b - a); out = a + delta;` (in one expression the sum is
  canonicalised product first and the add takes the product's register): 100;
- with a separate variable for the scale again, `h3` before `h4` and the natural factor order: 165, every float
  register right but `h2`, the in-tangent and three TCB products; then the last step: `f32 h2f = s2 * 3.0 - s3 - s3; h1 = 1.0 - h2f;
  h2 = h2f;` in place of `h2 = (f32) (...); h1 = 1.0 - h2;`: 0. The block form `{ f32 h2_f = ...; h1 = 1.0 -
  h2_f; h2 = h2_f; }` is 0 too.

Why the last step works (explain_regs.py, greg dump): written as one statement, `h2` is a global pseudo of
priority 0.10 and the loop's in-tangent (priority 0.52) takes `$f10` first. With the float temp read first, CSE
turns `h2 = (f64) h2f` into a copy of the conversion `h1`'s statement made in `$f10`, so `h2` gets a copy
preference for `$f10`; find_reg's first pass then skips `$f10` for the in-tangent (a lower-priority conflicting
pseudo prefers it), which lands in `$f12`, and every later register falls into the target's places.

Failed experiments that would otherwise be repeated:
- the float `h2` in the loop (`k1 * (f64) h2`): the conversion is never hoisted (it is after the loop's
  conditional arms, and float conversions may trap), 840-1010;
- reusing the dead `s` for the previous key's scale (`set_once_local_reuse`, prove_chain's best at 165/100):
  closer for a while, but the target keeps `s` and that scale in different registers; the match has a variable
  of its own for each scale;
- statement interleavings of the basis and the four TCB products (2,520 orders): all the same, sched1 reorders
  the block and live lengths come from its order;
- `-O1`, `-mips2`, `-g`, `-fno-schedule-insns`, `-fno-strength-reduce`: all far worse.

What is controlled evidence and what is one function: the copy-preference mechanism is read from this
function's greg dump and its allocation table; the rewrite is decomp-repair rule
`rounded_double_reader_float_temp` (and the lerp step `double_lerp_product_block_local`, #4763), each checked
to give the step's score from the C before it. One function.
