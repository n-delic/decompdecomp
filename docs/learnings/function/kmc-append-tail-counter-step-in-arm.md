---
title: An append loop's last conditional append copies and steps the counter in the arm (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: controlled
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 99-instruction N64 password encoder: one loop packs a call's bits into a bit buffer, a second packs the buffer's bits
five at a time and appends a table character to the output string each time a group is full
(`v = n; n += 1; out[v & 0xFFFF] = T[acc & 0xFF];`), and the tail appends the last partial group, if any, and writes the
terminator. The saved best stopped at 225, every row in the tail: the target copies the counter in the branch's delay
slot (`beqz $v0, ..; addu $a0, $t0, $zero`), steps `$t0` before the store (`addiu $t0, $t0, 1`) and writes the
terminator at `$t0`; ours kept m2c's cursor in `$a0` and stepped it after the store.

The source change, and the measured result before and after (scores, the judge used):

The app's standalone judge (`fast_judge.py`), each row an edit of the saved best's tail:

| tail | score |
| --- | --- |
| saved best: `d = t0; if (c) { do { out[d & 0xFFFF] = v; } while (0); d += 1; } do { out[d & 0xFFFF] = 0; } while (0);` | 225 |
| `if (c) { out[t0++ & 0xFFFF] = v; } out[t0 & 0xFFFF] = 0;` | 360 |
| `if (c) { v_c = t0; t0 += 1; out[v_c & 0xFFFF] = v; } out[t0 & 0xFFFF] = 0;` (the loop's own copy local) | 105 |
| the same with `d` (or a fresh block local) as the copy | 0 |

The matching tail is the loop body's own append, written again for the last group. m2c's cursor lives from before the `if`
to the terminator, so it is one pseudo across both blocks and takes the copy's register with the step after the store.
Reusing the loop's copy local in the arm makes that local live in two blocks too, and every register of the second loop
moves round (105, register rows only). The app recorded the match with the last row's source.

decomp-repair rule `conditional_append_counter_step` (RetroReversing/decomp-repair#4122) writes the rewrite: 225 -> 0 from
the saved best and 410 -> 0 from its plain form (fences stripped). None of the library's other families moved the saved
best (244 children of 372 families, all 225 or worse).

Failed experiments that would otherwise be repeated:

- `out[t0++ & 0xFFFF]`: the mask comes before the step (360).
- Reusing the loop body's copy local for the tail's copy (105).

What is controlled evidence and what is one function:

The table is controlled (one edit at a time, the same judge, the same profile). That the shape is m2c's general tail of
an append loop is one function's evidence.
