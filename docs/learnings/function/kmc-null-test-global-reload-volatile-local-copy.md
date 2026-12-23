---
title: A null test on a global loaded again before the flag test is a volatile pointer copied to a local (KMC GCC 2.7.2 -O2 -g)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

A 125-instruction N64 handler, `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g` (its own profile was `-O2` without `-g`;
the neighbours use `-g`). Six global actor pointers; each arm tests the pointer and a flag bit, writes three bytes
through a member and clears the bit. Three of the arms load the global once. The other three load it twice in a row with
no store or call between: `lw $v0, G; beqz $v0; nop; lui $v1; lw $v1, G; lw $v0, 0($v1)`.

The source change, and the measured result before and after (scores, the judge used):

The saved best (1580) used `do {} while (0)` fences and a volatile cast on one of the three globals. A typed rewrite
with a goto dispatch scored 645 under `-g`; the only rows left were the second loads. Declaring the three globals
`T * volatile` and writing each reloading arm as `if (G != 0) { T *a = G; if (a->flags & 1) { .. G->flags &= ~1; } }`
was exact (fast_judge and the app's judge, 0). The other three arms keep plain pointers.

Failed experiments that would otherwise be repeated:

All 645: nested ifs, `&&`, `do`/`while` wrappers, `while (..) { ..; break; }`, `switch` on the bit, a user label, inline
helpers, a dead assignment after the inner `if`. A volatile cast on the test only, `*(T * volatile *) &G != 0`, scores
900 (it builds the address with `addiu`). A `switch` on the argument for the dispatch adds a `slti` the target lacks.
`prove_chain --families all` from the 645 source (400 variants) found nothing: the reload families declare a global
volatile but none adds the local copy, and JSON rules cannot edit externs.

What is controlled evidence and what is one function:

One function. The volatile qualifier is inferred from the target's two loads; no other use of these globals shows it.
