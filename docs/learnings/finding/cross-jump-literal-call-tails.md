---
title: cross jump literal call tails
kind: finding
compiler: sn-n64-281 -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: observation
date: 2026-12-09
---

What the function (or case) looked like and the exact compiler and flags:

An 1100-instruction N64 game-object state handler (SN GCC 2.8.1, the flags above), a nested `switch` whose arms each
end in `func(obj, K)` with one or two field stores, then the shared `obj->state = 0; return;` exit. m2c writes the
arms as `var_a1 = K; var_v0 = M; goto block_140;` through a chain of labels (`block_140: p->flag = 0; block_141:
p->mode = var_v0; goto block_58; block_58: func(obj, var_a1); obj->state = 0; return;`).

The target sets `$a0`/`$a1` in every arm before jumping straight to the one `jal` (the arms' literals stay in each arm;
only the `jal` and the epilogue store are shared). That is GCC's jump2 cross-jumping of per-arm calls written with
literals, not a shared call in the source: a shared `func(obj, var_a1)` would set `$a0` once after the label.
Reading the delay slots this way (which register is set in which arm) tells the two shapes apart in minutes.

The source change, and the measured result before and after (scores, the judge used):

- Every arm written as its own copy with literals (`p->flag = 0; p->mode = 5; func(obj, 0); goto exit;`):
  5270 -> 4970 in the session's chain (with other edits), and on the saved source 20920 -> 19650 for the best single
  child of the new decomp-repair family `goto_chain_tail_literal_copy` (fast_judge, the app's judge).
- `obj->state = 0; return;` copies written as `goto exit;` to the label holding that exit: 20920 -> 19015
  (`exit_run_label_goto`).
- A store value that is also the call's argument, `p->mode = 2; func(obj, 2);`, where the target has
  `li v0,2; sw v0; move a1,v0`: as `k = 2; p->mode = k; func(obj, k);` (a `u32` local) 4970 -> 4905 (app 4670 -> 4605).
- `p->x = obj->h ^ 0xC;` with `h` an `s16` field and `p->x` an `s32`: written in one expression GCC computes the xor in
  16 bits and sign-extends (`lhu; xori; sll; sra`); through an `s32` local (`w = obj->h; p->x = w ^ 0xC;`) it is the
  target's `lh; xori` (7 fewer non-offset rows; the score rose because every later branch offset moved by 8 bytes).

Which copy survives cross-jumping (the earlier or the later arm) still differed from the target in four places; the
order sched1 gives a store and the argument moves before the call (`sw` before or after `move $a1`) decides which arms'
tails are identical at jump2, so it decides the survivor. Not read in jump.c yet: a hypothesis.

Failed experiments that would otherwise be repeated:

- Reverting all literal copies to m2c's goto form (shared `func(obj, var_a1)`): 4970 -> 8125.
- `func(obj, p->mode)` read-back, `func(obj, p->mode = 2)`, an `s32` local instead of `u32`: no better than the literal.

What is controlled evidence and what is one function:

One function. The family scores are single children judged on its saved source; the rules are observations.
