---
title: Separate a masked index from a sibling threshold and fence the positive update
kind: function
compiler: KMC GCC 2.7.2
evidence: controlled
date: 2026-12-05
---

An N64 function had a byte-indexed mode and an alternate signed-step loop. The target put the masked mode index in `a3` and the alternate arm's halfword threshold in `t0`. The saved source reused one word for both roles. Under `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O1 -g`, the original score of 225 included a misplaced counter increment. Restoring an increment on every iteration, separating the shifted word from its signed test and reusing the original word for the real final index brought a trial to 110. A later faithful intermediate scored 15 with only three register differences.

On that 15-score source, move the masked index into an unused word local and wrap the positive comparison and update in a one-shot `do { } while (0)`. The pair scored 0 while retaining the original count-initialization fence. The index edit alone scored 75, and the new fence alone scored 15. Removing the count-initialization fence alone scored 45. Adding that removal to the winning pair also scored 0, so the repair leaves count initialization as written.

The Rust-only `split_masked_index_threshold_fence` family emits the verified two-edit source from the faithful intermediate and requires the target's separate index and threshold registers. The apparent allocation-weight effect of the one-shot scope remains a hypothesis.
