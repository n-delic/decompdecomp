---
title: IDO float multiply: a scalar read as (&v)[0] lets source order decide against an indexed factor; a param+K local inlined frees its slot
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-07
---

What the function (or case) looked like and the exact compiler and flags:

Three small functions of an N64 flight game built as C++ with IDO 7.1 (flags above), each a near-miss of 5 or 10:
a 34-instruction setter `o->f = D[g(o)].a * arg1 * (f32)1.0` (`arg1` a float parameter spilled across the call;
`D` a 12-byte record table), a 30-instruction power-of-two scale `return fv1 * (&D)[arg1]` (`fv1` a float local),
and a 27-instruction setter that passes `arg0 + 0x70` to three calls and keeps a float call result for two stores.

The source change, and the measured result before and after (scores, the judge used):

- Multiplies: the target's `mul.s` takes the scalar first; every spelling took the indexed load first (the rule in
  `ido-float-mul-global-factor-order.md`: an indirect-load factor goes first whatever the source order). Reading the
  scalar as `(&v)[0]` makes both factors indirect, and then the factor written second became the first operand:
  `D[g(o)].a * (&arg1)[0] * (f32)1.0` 10 -> 0, `return (&D)[arg1] * (&fv1)[0]` 5 -> 0 (app judge). The other order
  stays at 10 / 5. decomp-repair `float_mul_scalar_indirect_factor` offers both orders.
- Frame: m2c's `temp_a0 = arg0 + 0x70; sp18 = temp_a0;` gave a 0x28 frame against the target's 0x20. The target's
  0x18 slot is IDO's own spill of the common subexpression; written as `(arg0 + 0x70)` at each use (no local for it)
  while the float result keeps its local: 5 -> 0. decomp-repair `offset_pointer_local_inline`.
- `* (f32)1.0` stays a real multiply where `* 1.0f` folds away (3 instructions missing).

Failed experiments that would otherwise be repeated:

Swapped factors, `(f32)` casts on either factor, `*&arg1`, a float local for the table value, product or scale, an
index local, a record pointer local, a 2D `f32 D[][3]` view, an inline scaling helper (all 10 or worse). For the
frame: dropping only the float local breaks the `sub.s` from `$f0` (966); one `s32` local for the sum and no float
local still 0x28 with a chained assignment.

What is controlled evidence and what is one function:

Three functions matched in the app; each family reproduces its match from the pre-fix source under the standalone
judge. `(&v)[0]` is scaffolding-like spelling (the same value) and is reported as such.
