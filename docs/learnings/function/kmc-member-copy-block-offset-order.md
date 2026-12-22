---
title: A block of member copies is written in destination-offset order, its in-place scales after the copies they read (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 126-instruction N64 racing-game state snapshot, `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2` (the function's own
profile). It opens with 17 straight-line member stores through one record pointer: float copies
(`p->m738 = p->m23C;`, ...), an integer parameter store, and three in-place scales of copied members
(`p->m738 *= p->m8B0;`, each reading `m8B0` again). Every instruction was right; only the order of the loads and
which floats went to `$f20..$f26` differed (score 405). m2c had written the stores in the target's scheduled order.

The source change, and the measured result before and after (scores, the judge used):

The game wrote the plain copies in ascending destination-member offset (`m724, m728, m72C ... m740`), then the
three scales together, then the remaining copies (`m744 ... m758`), also in offset order. Only that reorder,
applied to the saved m2c best, took it from 405 to 0 (fast_judge, confirmed by the app's judge). The clean
typed-record version was exact with the same order, with or without m2c's address temps.

Failed experiments that would otherwise be repeated:

- `prove_chain --families all` (all 997 children judged) and `--fp-flip`: nothing better. `offset_store_order`
  only handles raw-offset stores (`*(T *)((char *)p + K) = v`) and `p[N] = v` with pure values, so it never
  sees `p->m = p->n` (repair list 1797911037-42fb asks for that extension).
- Single-statement moves: a hill climb stalls at 405 (the clean typed form without m2c's address temps stalls at 475).
- Sorting only the leading run of copies (up to the first `*=`): 1040. Interleaving each `*=` right after its own
  copy: 2332. The scales must stay a group after the last copy they read.
- A plateau-accepting random walk over the block's order found 40 after about 3,400 orders; the last step (the
  three copies `m72C, m730, m734` in field order) was by hand.

What is controlled evidence and what is one function:

One function. The mechanism is a hypothesis from sched.c: the first scheduler schedules the block backwards and
breaks ties among ready insns by `INSN_LUID` (source order) after priority and the birthing boost, so with many
independent loads and stores the written order decides which loads are hoisted (here two `m8B0` loads above an
earlier store) and so the float registers local-alloc gives out. Not traced insn by insn. When m2c's draft of a
straight-line member-copy block has every instruction right but the loads in a different order, try destination-offset
order first.
