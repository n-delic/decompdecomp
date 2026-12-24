---
title: A stored-count loop written as a for, and a retry-picked index copied out of a block local (SN GCC 2.8.1)
kind: function
compiler: sn-n64-281
evidence: observation
date: 2026-12-24
---

A sound-variant picker (98 instructions, `-G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64`): it refills a
byte list, draws a random entry until it differs from the last one, then closes the gap in the list.

From the saved best (285), one edit gives 0: m2c's `G = (t = E); c = t <= 0; if (!c) { do { B; i += 1; } while (i < G); }`
(with `do { } while (0)` fences) written as `G = E; for (i = 0; i < G; i++) { B; }`. Fences opened alone 810, the same
as a guarded `do-while` 340, a `while` 320.

From a plain typed rewrite (110), one edit gives 0: the retry loop's index is its own local, copied into the counter
after the loop (`do { r = f(n); x = T[r]; } while (x == last); i = r; for (; i < K; i++) ...`), a block local being
enough. The target shows `move $v1, $v0` and `move $a1, $v1` in the branch's slot; copying inside the loop body is 125,
one variable for both 110.

Rules: decomp-repair `stored_count_flag_guard_loop_for`, `retry_pick_index_block_local` (RetroReversing/decomp-repair
#5262). Controlled: the two measurements above on this one function; no other function was tried.
