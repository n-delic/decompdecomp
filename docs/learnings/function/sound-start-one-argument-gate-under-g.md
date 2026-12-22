---
title: A callee matched with unused parameters misleads callers: one-argument call, u16 id (KMC GCC 2.7.2 -g)
kind: function
compiler: KMC GCC 2.7.2 -O2 -g
evidence: observation
date: 2026-12-22
---

A 78-instruction sound starter: guards on three flags and a table count, a gate call on a halfword id, then a
12-word parameter record built on the stack and handed to the queueing function. KMC GCC 2.7.2
`-G0 -mips3 -mgp32 -mfp32 -O2 -g` (the profile its matched neighbours use; the function started under `-O2`).

The gate is a stub that always returns 1, matched earlier with three unused parameters after the id. The saved draft
copied that prototype and passed four arguments; the target sets only `$a0`. Scores from the app's judge
(`fast_judge.py`), in order:

| step | score |
| :-- | --: |
| saved best, `-O2` | 770 |
| `-g` added | 610 |
| gate declared and called with one argument | 325 |
| id local `u32` -> `u16` (`lhu $a0; andi $s0,$a0,0xFFFF; move $a0,$s0`) | 60 |
| id load written before the `f32` load | 0 |

`prove_chain.py --families all --flags='... -O2 -g'` from the saved best finds all three source steps
(`call_arity`, `wide_local_to_halfword`, `statement_group_order`), so the only thing missing is trying the library
under the `-g` profile. When a matched callee's extra parameters are all unused, check what each caller's target
loads before trusting that arity.

One function's result; nothing here was isolated as a compiler rule.

The final source without `-g` scores 160.
