---
title: KMC GCC sort swap behind a tie-break: the guard is a continue that skips it
kind: function
compiler: gcc-2.7.2-kmc
evidence: verified
date: 2026-12-22
---

A 222-instruction N64 standings sort, `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2`: it marks a player finished, copies
the finished players' ids and times into a frame `s16 ids[8]` / `f32 vals[8]`, bubble-sorts them by time with a
byte rank as the tie-break, and writes each player's place back. The saved best was m2c's draft at 6037.

Judged with the app's judge (`fast_judge.py`, the last step confirmed by `compile_and_diff`):

- A typed rewrite from the target (record arrays the matched neighbours already declare, the two frame arrays, `for`
  loops on `s16` counters): 1085.
- The first parameter `s32`, not the callers' `s16` prototype (the target never sign-extends `$a0`): 285.
- The key compare as `vals[j] >= vals[j + 1]` (loads in the target's order): 245 (`relational_operand_mirror`).
- `n = -1;` moved into the first loop's header after the counter, `for (i = 0, n = -1; ...)`: 125
  (`literal_init_into_for_header`, decomp-repair main since v0.6.1127).
- The swap's guard `if (vals[j] != vals[j + 1] || rank[ids[j]] >= rank[ids[j + 1]]) { swap }` inside
  `if (vals[j] >= vals[j + 1]) { ... }` written as the guard that skips it:
  `if (vals[j] == vals[j + 1] && rank[ids[j]] < rank[ids[j + 1]]) { continue; }` then the swap: 0. An empty arm
  (`if (..) { } else { swap }`) and `!(C >= D)` for the second test are also 0.

What the last step changes: with the `||` guard the swap's first address (`sll $v0, $a1, 1` for `&ids[j]`) is computed
once in the delay slot of the `c.eq.s` branch and the tie-break computes its own; with the guard skipping to the step the
swap computes it after its label and the tie-break's `sll $a0, $a1, 1` fills the slot, as the target has it. Why the
`||` form shares the address is a hypothesis (not read in the compiler's source).

Failed experiments: `if (A > B || (A == B && C >= D))` in one condition, 570 (`c.lt.s` and `bc1tl`); `u16` for the swap
temporary, no change (125).

The library: `or_guard_continue` only takes an `if (A || B)` that is itself the loop body's last statement and gives no
child here; decomp-repair rule `nested_or_guard_continue` (#4634) takes it nested in the loop body's one `if`.

This is one function; each step's score is measured, the reason for the last one is not.
