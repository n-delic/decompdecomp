---
title: Two strip loops: strength-reduced locals written back and one set of locals for both loops
kind: function
compiler: sn-n64-281 -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp32
evidence: observation
date: 2026-12-04
---

What the function (or case) looked like and the exact compiler and flags:

An N64 display-list builder of 3,047 instructions, built by SN GCC 2.8.1 with a per-function `-mfp32` (the target
uses only even float registers). Near its end it has two copies of one loop over two tables of strips. For each strip
entry `{ count, k, idx[k], records[] }`, the loop writes the vertices, then a `gSP1Triangle(DL++, j, j + 1, j + 2, 0)`
loop with `j += 3`. Five Opus sessions had left it at 220 under `-mfp32`, with 24 register and order rows: t0..t3
rotated in both triangle loops, the 0x05000000 `lui` out of place, the head's second word in `$a3` instead of `$a0`,
and the entry pointer in a reload register instead of `$v0`.

The source change, and the measured result before and after (scores, the judge used):

All scores are from `fast_judge.py` (the app's judge), confirmed by a `compiler_experiments` trial (exact, applied
with `suggest`).

1. 220 -> 175. m2c's `var_t2 = 4; var_t1 = 2; ... var_t2 += 6; var_t1 += 6;` are the loop pass's reduced givs of
   `(j + 2) * 2` and `(j + 1) * 2`. Write them back as those expressions inside the command word, with the
   delay-slot temporaries inlined, and open the fence around `j += 3`. A fenced step is not a biv, so nothing is
   reduced (4635). The reduced registers are then loop.c's own single-set pseudos, inserted after the hoisted
   constant, which is the target's preheader order. Family `stepped_giv_unreduce`.
2. 175 -> 65. One counter `j` and one count local for both loops (`var_t0_2` -> `var_t0`, `temp_a0_8` ->
   `var_a3_2`). Each alone was worse (205, 175). The shared pseudo has the refs and live length of both ranges
   (`floor_log2(refs) * refs / live`: 34/96 for `j`, 91/288 for the count), which puts it before the reduced givs
   in global.c's order. Family `parallel_loop_role_share`.
3. 65 -> 30. The entry pointer read through one shared local at both heads (`entry = sp130;` / `entry = sp134;`),
   and the `idx` pointer shared too (`temp_t9` -> the first loop's). A copy used only in one block is folded away by
   cse (`make_regs_eqv` keeps the older register), so only a local mentioned in the second loop survives. `idx`,
   once set in both loops, is no longer single-set, so sched.c's birthing rule stops sinking `idx = e + 8` to its use
   and the entry's life ends before `$v0` is reused. Alone, the pointer was 620 and `idx` was 40. Family
   `parallel_loop_head_capture`.
4. 30 -> 10. The head's second word `k` in a local of its own, shared by both heads (the target's `$a0`). Family
   `parallel_loop_head_read_local`.
5. 10 -> 0. The second loop's starts written `i = j = 0;` like the first. Family `constant_init_chain`.

prove_chain-style replay: from the 220 source, each step's best child of the two families is the source above, and
the last one is exact.

Failed experiments that would otherwise be repeated:

- Computing the triangle indices from the counter (`i * 3`, or `j = i * 3;` in the body): 1420. `j` is its own
  biv in the target.
- Fencing `j += 3` for weight: 4635 (it stops being a biv).
- An entry-pointer local in the first loop only: cse folds it away (220). Mentioned in the second loop but without the
  shared `idx`: 620, because the first scheduler sinks the single-set `idx` and the pointer then loses `$v0`.
- Sharing every other aligned local of the two loops: the vertex counter, out pointer and record pointer are neutral,
  but the strip count (`var_t6`, 90) and the triangle counter `i` (130) are worse.

What is controlled evidence and what is one function:

One function. The global.c priority formula, cse's canonical-register rule and sched.c's birthing rule are read from
GCC 2.8.1's source in the toolchains folder; SN's own build has no source, but its dumps agree with them.
