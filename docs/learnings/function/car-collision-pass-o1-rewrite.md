---
title: A 1311-instruction collision pass rewritten plainly at -O1 (43562 -> 0)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O1
evidence: verified
date: 2026-12-02
families: declaration_front, member_test_local, call_result_reuse, continue_step_guard
---

What the function (or case) looked like and the exact compiler and flags:

An N64 racing game's per-frame car collision pass: four loops over six cars (pair distances into a sort-key
table, push-apart, a speed weight per car with a five-arm `switch` on the car type, the pairwise velocity exchange
with `sqrtf` and two angle helpers), then a quicksort per row. 350 attempts under the project's -O2 had reached 43562;
11 of its 12 nearest matched neighbours were -O1, and so was it. Signs of -O1 in the target: `lui $at; addu $at,$at,i`
table stores (no strength reduction), no scheduling, float constants (0.0, 10.0) hoisted into registers, a float
`0.0` kept in `$fp` (an integer register) when the float registers ran out.

The source change, and the measured result before and after (scores, the judge used):

Plain C written from the assembly (typed `Car`/`Obj` records, `u16` counters, a real `switch`) scored 2737 under
-O1 (fast_judge, the app's judge). Then, each measured: the `valid` flag `u8` (no `sltu` normalisation, 2337);
loop 1's distance temporaries block-local instead of shared with loop 4 (2057 alone); `j = i + 1` assigned before
the `ri` if-chain (1937 alone); the `sqrtf` result staged in `speed` before `D[i] = speed * 150 + w` so the store
address is computed after the call (1272 alone; the three together 312); `f32 rAx, rAz, rBx, rBz;` declared first,
since reload numbers spill slots by pseudo number (280); the car type read once into an `s32` local for the
`== 7` / `== 6` chain (320, worse alone); the second speed `sqrtf` result written into the now-dead `speed`
(10); the `if (i == j || !flag) continue;` head written as a guarded block (0).

The last step is `preserve_subexpressions_p` (stmt.c): within `n_non_fixed_regs * 3` (180) insn UIDs of the innermost
loop's start label, a `PLUS`'s first operand is expanded into a fresh pseudo, later into the target register, so
`sqrtf(a*a + b*b)` put `a*a` in `$f2` or straight in `$f12`. The `continue` form spent 8 more UIDs before the
second `sqrtf` (187 vs 179). Measure UIDs with `cc1 -dr` before trying spellings: rows that move only the first
product of a sum between `$f2` and the argument register mean this.

Failed experiments that would otherwise be repeated:

`valid & (i != j)` (4237), `i != j && valid` (3882); `u16`/`s8` type locals (525, 927); reusing `dist`/`s`/`projB`
for the second speed (295/100/325); moving `f32 speed;` anywhere in the declarations (10 everywhere); staging the
sqrt argument in a local (250).

What is controlled evidence and what is one function:

One function. The UID threshold is from the compiler source and measured (184 matched, 192 did not).
prove_chain from the 312 state with decomprepair 0.6.650 stalled at 32 (continue_step_guard, run_weight_scope,
default_expression_into_else); the three new families reproduce 312 -> 280, 280 -> 320 -> 10, and
continue_step_guard 10 -> 0.
