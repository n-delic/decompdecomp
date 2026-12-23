---
title: A menu state handler written once from the target, its save pointer an array element, its disjunctions flipped together (KMC GCC 2.7.2 -O2)
kind: function
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-23
---

An N64 menu state handler of 904 instructions: a five-way switch on the game mode that reads a save record and picks a
state, then a five-way switch on that state, four jump tables in all. The decompiler's draft (31398, 50 `goto`s, a
value local for each joined store) was not worth tuning. Written once from the target, with one record type for the save
block (`mode[m].e[i]`, one state record a mode), one local counter, a store in every arm and `switch` for each one-value
ladder, the first compile scored 7153. All scores are the exact judge's.

The source change, each step on the one before:

| step | score |
|---|---|
| typed rewrite | 7153 |
| the save pointer read as an array element, `extern Save *G[];` and `G[0]->m` (or a record's member, `G[0].p->m`) | 3300 |
| `if (A \|\| (n >= 2 && B)) G2 = 2; else G2 = 1;` as `if (!A && (n < 2 \|\| !B)) G2 = 1; else G2 = 2;` (4 sites) | 1990 |
| `if (A) X; else if (n >= 2 && B) X; else Y;` as `if (!A) { if (n >= 2 && B) X; else Y; } else X;` | 710 |
| the same flip for the disjunctions that store 3 or 1 (4 sites) | 0 |

- **Pointer global.** The target loads the pointer again after each store through it, and takes its address into `$s0`
  for two calls in a row. A plain scalar pointer keeps cse's copy across the store; an array element or a member is
  in-struct and does not. On the final source the scalar declaration alone costs 4133.
- **Flipped disjunctions.** The two spellings are the same through `.sched2` and first differ in `.jump2`: which arm
  comes first decides how far back cross-jumping shares the tails of different cases (here a `j` into another case with
  its `sltiu` in the slot). `if (!(A || B))` with the arms swapped compiles as the hand-inverted test.
- **An empty loop.** `li v,4; addiu v,v,-1; L: bgez v,L; addiu v,v,-1` is `for (i = 0; i < 5; i++) { }`: loop.c reverses it
  and the step above the label is the copy that filled the slot. The decompiler starts it at 3, which costs 1050 for
  two loops.

Failed experiments that would otherwise be repeated:

- No single flip of a disjunction scored below 710 (19 one-site children of `branch_polarity`), and of 216 combinations
  of six spellings at three places only the one with all three flipped was exact.
- `(&G)[0]->m` with the scalar declaration folds back to the scalar (4133). A one-member record view at every use,
  `(*(struct { __typeof__(G) p; } *) &G).p`, takes the address through a register everywhere (10580).
- One value local stored after each inner switch, as the decompiler writes it, costs 10125: an arm whose constant is
  already in a register (`if (s == 3) ... G = 3;`) has a store of its own in the target.

Evidence: one function, matched exactly. The loop and cross-jump explanations were read in the compiler's dumps; the
aliasing one is the known in-struct rule. decomp-repair `disjunction_constant_store_arms_flipped` (#5056) and
`empty_countdown_peeled_step` (#5058, #5059) carry two of the steps, `else_if_head_invert` already made the third; the
pointer-array step and the value local are on the repair list.
