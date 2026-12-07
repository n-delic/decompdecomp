---
title: Give a masked-argument call its own one-shot scope
kind: function
compiler: KMC GCC 2.7.2
evidence: controlled
date: 2026-12-05
---

An N64 state update called a helper from one switch arm with the low byte of a saved word. The earlier saved score was 895. A recorded 735 trial used `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -fno-expensive-optimizations -g`. The final exact trial used `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O1 -g`, with the helper prototype narrowed and a later byte initialization loop written with its own counter.

Keeping those later changes and removing only the one-shot `do { } while (0)` around the helper call reproduced a score of 40 under the final profile. The remaining eight rows exchanged two saved registers. Restoring the wrapper reproduced 0. The same helper is called with the same masked argument.

The existing `call_one_shot_scope` family offered the exact wrapper when run on the unwrapped source. The compiler's reason for giving the saved values different priorities remains a hypothesis.
