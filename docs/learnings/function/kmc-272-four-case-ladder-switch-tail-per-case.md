---
title: KMC GCC four-case digit switch with the statement after it in each case, and a truth local or-ed as != 0
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

A 214-instruction N64 digit-sprite update, `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2` (the function's own profile, no
change). It unpacks four nibbles of an actor word, reads a racer's speed through a slot table, and picks the hundreds,
tens or units digit by a selector nibble (`/ 100 % 10`, `/ 10 % 10`, `% 10`), case 3 drawing a separator and returning.

The target's selector code is GCC's compare tree for a dense four-case switch: `beq s2, 1`; `slti s2, 2` then `beqz s2`
(case 0) or return; `beq s2, 2`; `beq s2, 3`; return. Each digit case ends with its own `lh` of a global and jumps to a
shared test, and cases 0 and 1 keep two identical copies of the `% 10` magic-multiply code.

Judged with the app's judge (`fast_judge`, confirmed by the app's `compile_and_diff`: matched):

- saved best, a hand-written ladder copying the tree (`if (v == 1) .. else if (v < 2) { if (v != 0) return 1; .. } else
  if (v == 2) .. else if (v == 3) { ..; return 1; } else return 1;`), with the `if ((G != 1) & (idx == 0)) p->h = 0x64;`
  test after it: 7695.
- the ladder as `switch (v)` (default `return 1;`), the test still after the switch: 4585 (4215 with the last edit
  below). Cross-jumping then shares the cases' `% 10` code (`j` into the other case's `mult`).
- that test copied into each case that breaks (case 3 returns), nothing after the switch: 800. Cross-jumping can no
  longer merge the case tails, and each case keeps its global load, as the target does.
- `if (((s4 != a2) | s3) != 0)`, s3 a local set to `(x & 0xF) == 0`, written `if ((s4 != a2) | (s3 != 0))`: 0. With the
  bare local GCC branches on it (`bne; beql s3, $zero`); with both operands comparisons it sets and ors two flags
  (`xor; sltu; sltu $v1, $zero, $s3; or; beqz`). decomp-repair's `or_compare_materialized` gives `(t = (s4 != a2)) | s3`:
  105.
- the slot byte read back into its index local (`s0 = T[s0 * 0x30];` instead of a separate `u8 idx`): needed for 0
  (180 -> 0 as the last step; 7695 -> 7325 on the saved best alone). A separate `u8` local takes `$a3` and an `andi 0xff`.
- the `(s16)` casts on the quotients (`(s16)(a / 10) % 10`) make no difference (0 either way).

Rules: decomp-repair `gcc_four_case_ladder_switch_tail_into_cases` (7695 -> 980 in one child) and
`or_flag_local_ne_zero` (980 -> 180; 800 -> 0 from the hand chain). The index-local reuse is a Rust merge on the repair
list. No library family turned the ladder into a switch (`compare_tree_switch_repairs`, `assignment_tree_switch_repairs`,
`compare_tree_default_switch`, `compare_tree_shared_label`, `gcc_unsigned_ladder_goto_tail_switch` all gave none).

This is one function; each step's score is the exact judge's.
