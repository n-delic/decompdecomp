---
title: a float field scaled by one of two literals is *= in each arm, and a guarded copy is a chained store in an if/else (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function looked like: a 176-instruction N64 car-physics setter (racing game) writing a dozen float and
halfword fields of a car record through `M2C_FIELD`, then a counted loop over four wheel records (cursor stepped by
0x5C) storing one product per wheel. The saved best was 415 after the Deep Permuter; `prove_chain --families all`
found no improving child in 400 judged.

The source change, and the measured result before and after (the app's judge through `fast_judge.py`, then
`compile_and_diff`, which recorded the match):

1. m2c's float select
   `t = p->614 * 0.009f; v = 5.0f; p->41C = t; if (p->438 > 120.0f) { v = 7.0f; } p->41C = (f32) (t * v);`
   (inside a search's `do { } while (0)` fence) was the source's
   `p->41C = p->614 * 0.009f; if (p->438 > 120.0f) { p->41C *= 7.0f; } else { p->41C *= 5.0f; }`.
   The target compares first, loads 5.0 into the compare literal's register, and stores 0x41C in the branch's delay
   slot; the select local took a register of its own and pushed the compare after 5.0's load. 415 -> 120 alone.
   decomp-repair rule `float_select_scale_arms`.
2. `if (p->43C == 0) { p->442 = (u16) p->720; } p->444 = p->720;` was
   `if (p->43C == 0) { p->444 = p->442 = p->720; } else { p->444 = p->720; }`: the target loads 0x720 once in the arm,
   stores 0x442, and jumps to the cross-jumped `sh 0x444` (`lhu; j; sh` / `lhu` / `sh`). 415 -> 315 alone, 120 -> 20
   after step 1. decomp-repair rule `guarded_store_chain_else`.
3. The wheel cursor's step `var_a1 = (s8 *)var_a1 + 0x5C;`, before the loop's last store, moved into the `for` header
   after the counter's step: the target steps the counter first (`addiu $a2, $a2, 1; addiu $a1, $a1, 0x5C`).
   415 -> 395 alone, 20 -> 0 after steps 1 and 2. decomp-repair rule `counted_for_cursor_step_to_header` (fourth site).

Pairs: 1+2 20, 2+3 295, 1+3 100, all three 0. Each step improves alone, so a greedy chain of the three rules reaches 0
from the saved best (decomp-repair #4157).

Failed experiments that would otherwise be repeated:
- Step 2 as two plain stores in the arm (`p->442 = (u16) p->720; p->444 = p->720;` then `else { p->444 = p->720; }`): 500,
  since the store to 0x442 makes cc1 load 0x720 again. The chain is what keeps one load.
- Step 1 with the fence only removed, or as `v = 5.0f; if (c) v = 7.0f;`, or as an if/else on `v`, all with `t * v`:
  345 each (from the state after steps 2 and 3, which was 295 with the fence). Only the `*=` in each arm matched.

What is controlled evidence and what is one function: one function; each score is the app's judge on the same source
with only the named edit changed.
