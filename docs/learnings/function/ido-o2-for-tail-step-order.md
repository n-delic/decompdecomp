---
title: IDO -O2 for-loop tail step order and preheader init placement
kind: function
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: observation
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

- 132-instruction N64 menu renderer (`func_802CAA44` in `aero-fighters-assaul`) built with `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`.
- Two nested loop sections: an outer loop over rows `2..3` (inner `2..3`) drawing selectable options from a 5-column 2D string pointer table (`D_803272F0[i][j]`, whose row 2 starts at `D_80327318`), and an outer loop over rows `0..4` drawing row labels (`D_803272DC[i]`) and an inner loop `0..3` drawing save list entries (`D_80327354[i][j]`).
- The saved m2c draft (score 580) was missing the 5th and 6th arguments (`row`, `col`) on `drawSaveListEntry`, used raw byte-pointer `do/while` + `goto` loops, and reused a variable across loops.

The source change, and the measured result before and after (scores, the judge used):

- All scores measured with the app's exact judge (`fast_judge.py` / `compile_and_diff`, `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`):
  1. Saved m2c draft (`best.c`): **580** (missing `sw $s2, 0x10($sp)` and `sw $s0, 0x14($sp)` on `drawSaveListEntry`, plus register/order diffs).
  2. Added missing args to `drawSaveListEntry` alone (`cand1.c`): **930** (all instructions present, 0 missing/extra in body, regalloc/order only).
  3. Replaced m2c `do/while` + `goto` with natural `for` loops, typed 2D arrays `char *D_80327318[][5]` / `D_80327354[][5]`, prototypes, and explicit `y = 0x7E;` / `y = 0xA2;` with `y -= 0x12;` at the bottom of each outer loop (`cand3.c`): **650** (0 register diffs across all 132 instructions; only 9 operand diffs: `D_80327318[i - 2][j]` emitted `D_80327340` + `-0x28($s1)`, and `addiu $s3, $s3, -0x12` sat *after* synthetic IV updates `$s7 += 0x14` and `$fp += 0x14`).
  4. Typed the first 2D array at its true base `extern char *D_803272F0[][5]` and hoisted `y -= 0x12` into the `for` header increment before `i++`, with `y` initialized inside the `for` header (`for (i = 2, y = 0x7E; i < 4; y -= 0x12, i++)`, `cand7.c` -> `for (y = 0x7E, i = 2; ...)`, `cand8.c`): **120 -> 50** (both loop tails matched 100%; only preheader init ordering of `y` vs `%lo(...)` differed).
  5. Moved `y = 0x7E;` and `y = 0xA2;` back to statements immediately *before* each `for` loop while keeping `y -= 0x12, i++` in the `for` header (`y = 0x7E; for (i = 2; i < 4; y -= 0x12, i++)`, `cand9.c`): **0 (byte-identical)**, confirmed in app (`compile_and_diff`, revision `29f6640949758a8c454f`).
- Rust-only repair family added: `for_tail_step_to_header` (`RetroReversing/decomp-repair#3815`).

Failed experiments that would otherwise be repeated:

- Computing `y = 0xA2 - (i * 0x12)` inline or at the top of the loop body (`cand2.c`, `cand4.c`): **2025**. In loop 1, `y` is only used inside `if (strLen(...) != 0)`, so IDO does not strength-reduce `0xA2 - i * 0x12` there and emits a `multu`/`mflo`/`subu` inside the `if`.
- Stepping an explicit row pointer `char *(*row)[5] = D_80327318; ... row++;` (`cand5.c`: **150**, `cand6.c`: **310**): fixes the `D_80327318` base without `D_803272F0`, but changes argument-load scheduling around `drawSelectableOption` (`lw $a1, ($s1)` moves above `move $a0, $s4`).
- Putting `y = 0x7E` inside the `for` init clause (`for (y = 0x7E, i = 2; ...)`, `cand8.c`: **50**): IDO schedules `addiu $s7, $s7, %lo(...)` before `addiu $s3, $zero, 0x7e`; keeping `y = 0x7E;` as a separate statement before `for` schedules `addiu $s3, $zero, 0x7e` first (0).

What is controlled evidence and what is one function:

- One function (`func_802CAA44`, 132 instructions, `ido-7.1 -O2`), measured with the exact judge.
- Controlled comparison on the final matching structure: moving `y -= 0x12` from the loop body tail into the `for` header before `i++` directly controls whether IDO emits `addiu $s3, $s3, -0x12` before or after its synthetic induction-variable increments; placing `y = 0x7E;` before `for` vs in the `for` init clause directly controls whether `addiu $s3, $zero, 0x7e` is scheduled before `%lo(...)` (50 -> 0).
