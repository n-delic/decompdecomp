---
title: IDO 7.1 cached global loop bound local and sibling-branch counter reuse
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-14
---

What the function (or case) looked like and the exact compiler and flags:

- `aero-fighters-assaul` `func_8021B838` (93 instructions, N64, `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`; also verified byte-identical under `ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul`).
- The saved best (score 35, 7 regalloc diffs) cached `gActiveEntityCount` in a local `cnt` in the `else` branch (`cnt = gActiveEntityCount; __repair_phase_i = 0; if (cnt > 0) { do { ... gActiveEntityCount--; cnt = gActiveEntityCount; } while (__repair_phase_i < cnt); }`), while reusing the same local `cnt` as the loop index in the disjoint `if (arg1 & 4)` branch (`cnt = 0; ... cnt++; while (cnt < (s32) gActiveEntityCount)`).
- Because `cnt` held the bound (`$a0`) in `else` and the counter in `if`, IDO allocated `$a0` to `cnt` and pushed `gActiveEntityCount` to `$v1` in the `if` branch (target: `gActiveEntityCount` in `$a0`, counter in `$t0`).

The source change, and the measured result before and after (scores, the judge used):

- Measured with `fast_judge.py` (standalone exact judge) and confirmed via app `compile_and_diff` (`matched`, score 0):
  - Baseline (`best.c`): **35** (7 regalloc diffs).
  - Inline cached-global `cnt` back to direct reads of `gActiveEntityCount` in `else` only: **25**.
  - Inline cached-global `cnt` in `else` AND unify the `if`-branch loop counter `cnt` with `__repair_phase_i` (keeping `do-while` loops, with or without unused `s32 cnt;`): **0** (byte-identical).
  - Plain indexed `for (i = 0; i < gActiveEntityCount; i++)` in both branches (no `cnt` local): **0** (byte-identical under both `ido-7.1` and `ido-5.3`).
- Automated as the Rust-only `decomp-repair` family `cached_global_loop_bound_inline` (`RetroReversing/decomp-repair#3269`), which emits both the inline-only child (35 -> 25) and the combined inline + sibling-counter-unify child (35 -> 0) directly from `best.c`.

Failed experiments that would otherwise be repeated:

- Unifying `cnt` -> `__repair_phase_i` in the `if` branch alone while keeping `cnt = gActiveEntityCount;` in `else`: **40** (worse than 35 — fixes `$t0` in `if`, but moves `cnt` from `$a0` to `$v0` in `else`).
- Switching `best.c` unmodified to `ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul`: **35** (same 7 regalloc diffs).
- Local weight ladders (`local_weight_ladder`, `run_weight_scope`, `phantom_wide_local`) on `best.c`: 0 improvements across 743 trials.

What is controlled evidence and what is one function:

- Controlled ablation on one function (`func_8021B838`): inlining the cached-global local alone is a strict improvement (35 -> 25), unifying the sibling counter alone regresses (35 -> 40), and combining both is exact (35 -> 0). The exact register-allocation tie across disjoint arms is observed on IDO 7.1 and IDO 5.3 on this function.
