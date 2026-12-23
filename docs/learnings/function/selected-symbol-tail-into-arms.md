---
title: A pointer picked per arm with a shared store and call after the if was two direct symbol stores cross-jumped
kind: function
compiler: SN64 GCC 2.8.1 -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: observation
date: 2026-12-23
---

An 84-instruction N64 function queues one or two HUD sprites. The target loads both halfwords before the first
store, forms the symbol's address straight into `$a0`, and the two arms share `sh; jal; sh` at the tail.

The saved draft (score 55) aimed a pointer at a symbol in each arm and stored the second member and called after the
`if`; the address then went through `$v0` first. The source that scores 0 writes each arm in full on the symbol, with
two value locals of one width shared by the arm's copies (cross-jumping rejoins the tails):

    x = p->x; y = p->y; SPR_A.x = x; SPR_A.y = y; draw(&SPR_A);
    x = p->x + 10; y = p->y + 4; SPR_B.x = x; SPR_B.y = y; draw(&SPR_B);

Measured with the app's judge from the saved best: tail written in the arms with the pointer kept, 775; with the symbol
named instead, 60; locals reused for the first copy alone, 45; same-width locals alone, 55; all together, 0.
Writing the members straight from `p->x` with no locals scores 1085 (the stores may alias, so the loads interleave).
decomp-repair rule `selected_symbol_tail_into_arms` (#5228) makes the whole change as one child.

One function; the sub-scores are controlled runs on it. `prove_chain.py --families all` (400 judged variants of 2172)
did not improve on 55.
