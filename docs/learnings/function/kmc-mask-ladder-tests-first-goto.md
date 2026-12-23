---
title: A mask ladder with both bit tests ahead of its arms, and a joined flag tested in each arm (KMC GCC 2.7.2 -g)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: observation
date: 2026-12-23
---

A 175-instruction N64 stick-and-button axis reader. Two arms of a switch each hold a three-way choice on two bit
tests, where the target has `bnez` to the first arm, `beqz` to the third and `j` to the second, arms in order.

`if (v & A) {X} else if (v & B) {Y} else {Z}` gives `beqz` around X. The goto form `if (v & A) goto x; if (v & B)
goto y; goto z; x: ..; y: ..; z: ..` matches the layout. `if (!(v & B)) goto z; goto y;` is inverted back and
does not. A flag joined out of two arms and tested once (`v = t & K;` then `if (v != 0)`) takes another register;
written as `if (t & K)` in each arm it cross-jumps to the target's shared `beqz`.

Measured with the exact judge: saved best with `switch ((u32) x)` 2210, ladder rule 400, `single_use_inline` 255,
`global_array_member_read` 85, `normalized_phase_chain` 15, `joined_flag_test_into_arms` 10,
`cross_jump_join_tail` 0. Rules: decomp-repair `mask_ladder_tests_first_goto`, `joined_flag_test_into_arms`.

Failed: ternary chain (2900), `switch` on the masked value (1320), `do { .. break; } while (0)` (1180).

This is one function, not a controlled experiment.
