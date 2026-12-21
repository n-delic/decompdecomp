---
title: A float scale whose quotient takes the divisor's register and product the multiplier's (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

A 17-instruction N64 leaf, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2` (the project's profile), that scales a signed
byte global: `t = (f32) G / 40.0f; return (s32) (t * 32760.0f);`. Every instruction was right; only the float registers
differed. The target loads 40.0 into `$f0`, converts into `$f2`, then `div.s $f0, $f2, $f0` (the quotient in the
divisor's register), loads 32760.0 into `$f2` and `mul.s $f2, $f0, $f2` (the product in the multiplier's register),
`trunc.w.s $f0, $f2`. Every plain spelling gives the quotient in the converted value's register and the product in the
quotient's.

Why (read in the pass, local-alloc.c `block_alloc` and `combine_regs`): local-alloc ties an insn's output to the first
input operand that dies there (a commutative op's second operand only if the first can't be tied). So the quotient is
tied to the converted value and the product to the quotient. A tie is refused when the output already has a quantity
(it was set earlier in the block) or is not local (it dies more than once, or lives in more than one block).

The source change, and the measured result before and after (scores, the judge used):

Judged with the app's judge (`fast_judge.py`, then `compile_and_diff`: byte-identical).
- The divisor written into the quotient's own variable, `t = 40.0f; t = x / t;`: the quotient's pseudo is born at the
  constant's load, so it can't tie to the converted value and holds `$f0` with the divisor. Alone: 35 -> 15.
- The product kept in a local returned from both arms of a sign guard, `b = t * 32760.0f; if (b < 0.0f) { return b; }
  return b;`: `b` dies twice, so it is a global pseudo, allocated after the block's locals, and takes `$f2` beside the
  quotient; the arms are identical, so jump2 deletes the branch and its compare after allocation. Alone: 35 -> 20.
- Together: 0 (the matched source). Also exact: the multiplier in the product's own variable too (`b = 32760.0f;
  b = a * b;`) with the same guard.
- decomp-repair rule `float_scale_divisor_result_guard` (RetroReversing/decomp-repair#3995) writes both at once, from
  the plain form (35 -> 0) and from the saved best with a `do { return ...; } while (0);` fence (15 -> 0).

The guard is scaffolding (an identical-arm `if`), like `deleted_guard_keepalive`; no spelling without it was found.

Failed experiments that would otherwise be repeated:

- Nine plain spellings (one expression, `t /= 40.0f`, `32760.0f * t`, a constant local, an `s16` return, a staged
  `s32` result, inline helpers for either half): all 35, identical code. A fence around the return: 15.
- SN GCC 2.7.2 builds 0001/0004/0006 at `-G0 -mips2`, `-G0 -mips3`, `-G8 -mips2`: 1015 to 2085. Added `-g`, `-g3`,
  `-O3`, `-fno-schedule-insns(2)`, `-fforce-mem`, `-fno-expensive-optimizations`: no better.
- Both constants in their result variables without the guard (`a = 40.0f; a = x / a; b = 32760.0f; b = a * b;`): 40.
  The ties are right, but `b` (4 references over 3 insns) outranks `a` (4 over 5) in local-alloc and takes `$f0`;
  `do { } while (0)` fences that weight `a` also hold the constant loads in place (295) or weight the conversion (40).
- Guards that read the converted value (`if (f < t)`): it lives past the multiply and pushes 32760.0 into `$f4` (10).

What is controlled evidence and what is one function:

One function. The tie rules are read from the compiler's source and agree with the `-dl` dumps of each candidate
(`passes.py --save`); the deleted-guard mechanism is a hypothesis consistent with them.
