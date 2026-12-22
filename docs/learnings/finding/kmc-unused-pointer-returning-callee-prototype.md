---
title: A callee declared void * instead of void, its result unused, turns $sN field stores into $v0 stores (KMC GCC 2.7.2 -O2 -g)
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:
A 68-instruction N64 transform setter that calls an identity-matrix routine on its first parameter, stores about twenty
floats through that parameter and returns it. The target has `move $v0,$s1` before the stores and stores through `$v0`.
`gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g` (the profile of its matched neighbours; `-g` comes first, see below).

The source change, and the measured result before and after (scores, the judge used):
- The app's judge-worker: the saved best was 1065 at the project's flags and 265 with `-g` added.
- Passing the parameter to the call (`f();` to `f(arg0);`): 85. Every remaining row was `$s1` where the target has `$v0`.
- Declaring the callee `extern void *f(void *)` instead of `extern void f(void *)`, the result still unused: 0.
  `prove_chain.py --families all` finds both steps (`call_forwarded_arguments`, `void_callee_nonvoid_return`).

Failed experiments that would otherwise be repeated:
A local alias `m = (u8 *)arg0;` for the stores, at four places, compiled the same as without it (85). Assigning the
result (`arg0 = f(arg0);`) scored 496.

What is controlled evidence and what is one function:
One function. Why the declared return type changes which register the stores use was not traced in the compiler. The
IDO counterpart is `ido-void-callee-nonvoid-return`.
