---
title: a local field macro taking the pointee type keeps a global load below the stores
kind: function
compiler: KMC GCC 2.7.2 (gcc-2.7.2-kmc), -O2 -g -G0 -mips3 -mgp32 -mfp32
evidence: verified
date: 2026-12-23
---

What the function looked like: a 122-instruction N64 vehicle-pair contact handler (KMC GCC 2.7.2, `-O2 -g`). It stores
a state word at `0x3C` of two records held in globals, in two arms. The target loads both record pointers
(`lui`/`lw`, `lui`/`lw`) before the first `sw`. The saved best spelled the accesses with its own macro,
`#define FIELD(p, t, off) (*(t *)((s8 *)(p) + (off)))`.

The source change, measured by the exact judge: the state stores written as record members
(`((R *) p)->m3C = 1;`) 195 -> 55; then the argument of a `void f(void)` callee dropped (a global that only sat in
`$a0` because it was about to be stored through) 55 -> 0. The member stores are what let the second global's load
move above the first store.

Failed experiments that would otherwise be repeated: with the macro kept, chaining the two stores
(`b->s = a->s = 1;`) or caching the second pointer in a local scored 40-160 and only moved the loads around;
`prove_chain --families all` stopped at 95 from the best of those.

What is controlled evidence and what is one function: one function. `field_macro_struct_retype` does this rewrite for
a macro whose type argument is the pointer type (`(*(t)...)`) but not for this `(*(t *)...)` shape; with the macro
rewritten to the first shape, it and `stray_global_call_argument` reach 0 from the saved best.
