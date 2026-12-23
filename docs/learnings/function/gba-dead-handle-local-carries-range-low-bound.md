---
title: GBA tick with a resolved handle and a random target: the dead handle local carries the range's low bound
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: controlled
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

A 117-instruction GBA actor state tick, `old_agbcc -mthumb-interwork -O2`: resolve a `u16` handle against a base word,
set the animation of the actor's sprite and of the partner's, then count down or pick a random point in a rectangle
(two `u16` low/high pairs) and install the next callback.

The source change, and the measured result before and after (scores, the judge used):

Saved m2c source 2975; typed records with inline `set_anim` and `rand_between` 1500; then, in the app's judge:

- `extern u32` base symbol (not a literal address) with `slot`/`anchor` address locals and the never-true
  `if (o & 0x10000) o = 0;` (scaffolding): 65;
- the range blocks written out, with the handle local `o` as their low bound: 65 -> 35;
- one pointer local assigned before each `set_anim` call: 35 -> 0.

Ablations of the exact source: a separate low-bound local 65; two pointer locals 35; no dead bit-16 test 10;
the post-call stores through `actor` and no `self` copy 775.

Failed experiments that would otherwise be repeated:

Staging only `rand_between`'s first argument through the handle local (`o = R->a; x = rand_between(o, R->b);`) scores
835. With `rand_between` kept inline, the shared pointer local does nothing (65). `prove_chain --families all` stopped
at 55 from the 65 source.

What is controlled evidence and what is one function:

One function; each ablation changed one thing in the matching source. The shared pointer local is the decomp-repair rule
`thumb_two_calls_shared_pointer_argument`; reusing the handle local is queued as a repair request.
