---
title: IDO 7.1: dead m2c spill copies and separate if/else result locals inflate frame size together
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: controlled
date: 2026-12-11
---

## Symptom & compiler

N64 `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`, on a 62-instruction vector-normalization helper (`func_8021A370` in `aero-fighters-assaul`).

The saved m2c draft scored **15** and matched every instruction except the stack frame size (`0x50` vs target `0x38`, shifting incoming stack parameter `arg10` from `0x60($sp)` to `0x78($sp)`). It declared 10 `f32` locals:
- 3 pre-call vector components (`temp_fv1`, `register f32 temp_ft4`, `temp_ft5`),
- 3 dead write-only m2c spill copies (`sp24 = temp_fv1;`, `register f32 sp20 = temp_ft4;`, `sp1C = temp_ft5;`),
- 1 call result (`temp_fv0 = sqrtf(...)`),
- 3 post-call `if`/`else` join result locals (`var_fa0`, `var_fa1`, `sp2C`) storing `temp_fv1 / temp_fv0` (or `0.0f`/`1.0f`) before writing to `arg10`.

## Source change & measured results (exact isolated judge + live MCP judge)

Hypothesis (unconfirmed in IDO source, which is proprietary): under IDO 7.1 `-O2`, every top-level local reserves a frame slot in declaration order. Reaching the target `0x38` frame required all three steps together:
1. Drop the 3 dead write-only spill copies (`sp24`, `sp20`, `sp1C`).
2. Simultaneously merge all 3 `if`/`else` branch result locals (`var_fa0`, `var_fa1`, `sp2C`) back into their dead pre-branch source locals (`temp_fv1`, `temp_ft4`, `temp_ft5`).
3. Order the 4 surviving `f32` declarations in first-use order (`temp_fv1`, `temp_ft4`, `temp_ft5`, `temp_fv0`).

Controlled ablations on the exact same saved baseline (`best.c`, score **15**):
- Baseline `best.c` (10 `f32` locals, frame `0x50`): **15**
- Drop only the 3 dead spill copies (7 locals, frame `0x40`): **24** (worse)
- Merge only the 3 branch-result locals (keep dead spills, 7 locals): **21** (worse)
- Drop dead spills + merge all 3 branch-result locals, original declaration order (4 locals, frame `0x38`): **3**
- Drop dead spills + merge all 3 branch-result locals + first-use declaration order (`dead_spill_and_branch_local_merge` child[0]): **0** (byte-identical match)

## Failed experiments

- Single-pair `float_local_merge` ran 193 trials on `best.c` (0 same, 189 worse) because it skipped `register`-qualified declarations (`register f32 temp_ft4`, `register f32 sp20`), left dead write-only copies intact, and could not apply all 3 component merges plus declaration ordering in one step.
- Reusing incoming float arguments (`arg0`, `arg1`, `arg2`) for the branch results regressed to **4403**.
- Inner-block scoping `len` while keeping separate `nx/ny/nz` locals (6 locals) scored **24**.

## Automation & scope

Implemented as the Rust-only `decomp-repair` family `dead_spill_and_branch_local_merge` (RetroReversing/decomp-repair#2952). Verified on `best.c` via `decomprepair propose --only dead_spill_and_branch_local_merge`, whose first child scores **0** directly in the isolated judge.

Controlled evidence: the 4-way ablation above isolates each of the three transformations on one 62-instruction IDO 7.1 function.
