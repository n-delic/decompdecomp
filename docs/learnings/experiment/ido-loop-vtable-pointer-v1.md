---
title: ido loop vtable pointer v1
kind: experiment
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: observation
date: 2026-12-07
---

What the function (or case) looked like and the exact compiler and flags:

A 31-instruction loop in an N64 game written in C++ (IDO 7.1, the profile above): for each of `m->n` (a `u8`)
object pointers in an array, when the pointer is not NULL, clear a byte of the object and make one virtual call
through the vtable at `obj+0xB8` with the object as the second argument. The target keeps the count in `$v0`,
the object in `$a1` and loads the vtable pointer into `$v1` (`lw $v1,0xB8($a1); sb $zero,4($a1);
lh $t6,0x48($v1); lw $t9,0x4C($v1)`). Every candidate is identical except the vtable pointer in `$v0`: score 15.

The source change, and the measured result before and after (scores, the judge used):

No change found. The body is the game's own C++: IDO 7.1's `NCC` (the `edgcpfe` front end in the pinned
toolchain) compiles `struct Obj : A, Base { };` (A 8 bytes with the byte at 4, Base with its vptr after 0xB0 bytes
of data and `f` as its ninth virtual) and `if (o) { o->b4 = 0; o->f(o); }` to exactly the candidate, so the vtable
layout and the `this` adjustment are right; the C++ build has the same `$v0` as the C one.

Failed experiments that would otherwise be repeated:

* `compile_snippet.py` sweeps of about 15,000 C variants, each checked for `lw $v1,0xB8($a1)`: the count as
  `m->n`, an `s32`/`u8`/`u16`/`s16`/`u32` local, reloaded in the body, the tail or the loop increment; the vtable
  pointer as an expression, a local, a `&vt[9]` entry pointer or a typed entry array; `s16`/`s32` offset and
  function-pointer locals; `do { } while (0)` fences on every statement; declaration orders; line layouts;
  `for`/`while`/`do`/`goto` loops; callee return types `void`, `s32`, `u8`, `long long`, pointers; IDO 5.3 and -O3
  (with the body in a static helper). With one object pointer the vtable pointer is always `$v0`.
* NCC (C++) shapes: a member function of the manager, inline `reset()` members with and without a parameter,
  references to the array slot, getters, explicit base conversion. Same `$v0`.
* `$v1` appears only with a second live copy of the object pointer (two loads of `m->objs[i]`, or an inline member
  taking both `this` and a parameter): the object then sits in `$a2`/`$v0` and a `move $a1` is added; or with an
  offset/function-pointer local that takes `$v0` itself (`lh $v0` instead of the target's `$t6`). Neither is the target.

What is controlled evidence and what is one function:

One function (two register-allocation twins in the same game stay at 20 with a similar one-register shift). The
sweeps are controlled (one compiler, flags fixed, the asm compared by instruction); the reason the original's
`$v0` is busy at the vtable load is not known. Untried: a construct from the real translation unit that IDO keeps
in `$v0` across the load without emitting code (a C++ temporary, or a same-file function inlined at -O3).
