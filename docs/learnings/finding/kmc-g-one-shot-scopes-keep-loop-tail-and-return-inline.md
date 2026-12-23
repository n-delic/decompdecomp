---
title: One-shot scopes keep a loop's head, tail and return 0 from being merged (KMC GCC 2.7.2 -g)
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-23
---

A recursive tree walk of 121 instructions with one outer loop (`x->flags |= 0x80; if (x->c == NULL) return 1;`
at the head and again at the end), judged under `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g`, the profile of
its matched neighbours. The target keeps the head's and the loop end's flag store and test apart, and keeps the
recursion's `j end; move $v0,$zero` inline inside the inner loop.

The source change, and the measured result (app judge-worker, confirmed by `suggest`):

- Plain `if (..) return 1; do { .. } while (x->c != NULL);`: 1420 (the head is reached by a `j` to a merged tail).
- `do { x->flags |= 0x80; } while (0);` as the loop body's last statement: 860.
- Also `do { if (f(x) == 0) { return 0; } } while (0);` in the inner loop: 0. Both look like statement macros.

Failed experiments that would otherwise be repeated:

- `for (;;)` with the test at the end, `while`, and `for` with the store in its header: all 1770.
- Either scope alone, or a third one on the head's store: 750 to 1110.
- Outer and inner loops written with `goto`: no better than the loops.

The library reaches it by itself from the plain source under this profile: `prove_chain.py --families
goto_loop_weight_fence,shared_return` (1420 -> 860 -> 0). One function.
