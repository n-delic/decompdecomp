---
title: A __cmpdi2 test choosing between __floatdisf(q) and a doubled __floatdisf of q's half is (f32) of a u64 (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

An N64 game's timing update (93 instructions, KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2`) reads `osGetTime()` and a
64-bit global, divides one by the other as floats and keeps a triangle wave of the fraction. Each conversion in the target
is a call to a helper the project names `func_80014AE0` (libgcc's `__cmpdi2`) with `$a2`/`$a3` zero, a `blez $v0`, then
either `jal int64ToFloat` (`__floatdisf`) on the value or, in the other arm, `addiu $a0, $zero, 0; addiu $a1, $zero, 1;
and; and; srl; sll 31; or; srl; or; or` before the same call and an `add.s` of the result to itself. The saved best
(26 attempts, 2285) wrote both blocks out as calls: `if (func_80014AE0(t, 0) > 0) { fs0 = int64ToFloat(t); } else { fs0 =
2.0f * int64ToFloat(t >> 1); }`.

The source change, and the measured result before and after (scores, the judge used):

That block is GCC's own expansion of a conversion from an unsigned 64-bit integer (gcc-2.7.2-kmc-source optabs.c
`expand_float`, "Unsigned integer, and no way to convert directly": `emit_cmp_insn (from, const0_rtx, GE, ...)`, which for
DImode on MIPS is the `__cmpdi2` libcall compared with 1; the signed conversion on one side; on the other
"`(from & 1) | (from >> 1)`" converted, then `expand_binop (fmode, add_optab, target, target, ...)` "to undo the shift").
The source is the cast:

```c
f = (f32)osGetTime() / (f32)D_80019EF0;
f += f;
```

Judged with the app's judge (`fast_judge.py`, then `compile_and_diff`):
- saved best: 2285;
- each else arm written with the sticky halving, `fs0 = int64ToFloat((t & 1) | (t >> 1)); fs0 += fs0;`: 105 (one
  `mov.s` missing: the target's arm is the compiler's, not a user variable's);
- both blocks as `(f32) t` in the saved best, nothing else changed: 0; the plain form above: 0, submitted.

decomp-repair `u64_to_double_fold` (it had only the double form, `__floatdidf` with `r -= 2.0 * ...`) has two float
sites since #4321: the saved best's spelling (with an optional leading `x /`) and the sticky-halving spelling; its child
of the saved best is the 0.

Failed experiments that would otherwise be repeated:

- The `(q & 1) | (q >> 1)` spelling with the doubling as `r += r` gets every instruction but the `mov.s` of the call's
  result into the saved register: 105, and no reordering of it closes that.
- signatures.py's "the target sets `$a3`/`$a2`: the callee may take 4 / 3 arguments" leads are the 64-bit arguments'
  register pairs, not missing arguments.

What is controlled evidence and what is one function:

One function. The rule that `__cmpdi2` with a zero second argument, `blez`, and a doubled `__floatdisf` of the halved value
is the compiler's expansion of `(f32)` of a `u64` follows from GCC 2.7.2's `expand_float` and holds for any function built
by it; a `__floatdidf` and `add.d` pair is the double form.
