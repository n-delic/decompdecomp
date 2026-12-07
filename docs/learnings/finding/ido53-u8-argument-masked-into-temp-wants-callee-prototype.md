---
title: ido53 u8 argument masked into temp wants callee prototype
kind: finding
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: observation
date: 2026-12-07
---

What the function (or case) looked like and the exact compiler and flags:

An 18-instruction C++-style thunk in an N64 game built with IDO: `void f(u8 *this, u8 c)` calls a helper with
`(this, c)` and then a virtual function through the vtable at `this + 0x130` (entry delta at 0x78, function at 0x7C).
The target homes `$a1`, masks it into a temporary and copies it into the argument register:

```
sw   $a1, 0x1C($sp)
andi $t6, $a1, 0xFF
or   $a1, $t6, $zero
jal  helper
```

The helper was declared `s32 helper();` (m2c's unprototyped form). Under every source shape tried the mask landed in
`$a3` instead of `$t6` (4 register rows, score 20).

The source change, and the measured result before and after (scores, the judge used):

Declare the helper with the prototype its own matched C has, `void helper(void *, u8);` (`u8 *` works the same),
pass `c` straight, and build the function with ido-5.3 instead of ido-7.1 (same flags), applied as a per-function
profile through a `compiler_experiments` trial and `suggest`: 20 -> 0 (fast_judge and the app's judge).
From the saved best that copied `c` into an `s32 temp`, the local must narrow to `u8` too (prototype alone: 215;
prototype plus `u8 temp`: 0).

Failed experiments that would otherwise be repeated:

- Under ido-7.1 the prototyped form is 115 (the mask goes straight into `$a1`, no copy); unprototyped forms stay 20.
- Unprototyped call under ido-5.3: 20. `s32` parameter with `(u8)` or `& 0xFF` at the call: 285. Extra unused
  parameters (`$a2`, `$a3` homed): 230 and 620. `register`, `const`, `char`, K&R definition, a cfront-style vtable
  struct, `-O3`, `-g3`, `-mips1`: no change or worse.
- The `int *home = &arg1` scaffolding used by look-alikes reaches 0 under ido-5.3 too; the prototype is the faithful
  spelling, so prefer it.

What is controlled evidence and what is one function:

One function. The repair is `call_argument_width_prototype` reading a mask copied into the argument register and
filling an empty `()` prototype from the call's argument types (decomp-repair).
