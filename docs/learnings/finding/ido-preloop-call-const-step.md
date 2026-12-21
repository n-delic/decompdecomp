---
title: IDO 7.1 -O2 keeps a pre-loop constant in a callee-saved register when stepped across a pre-loop call
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

- `func_802CA7AC` (renamed `drawDeleteSaveScreen`, 78 instructions) in `aero-fighters-assaul` (N64), built with `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`.
- Before the loop, the target calls `drawTextAt(0x3C, 0x7E, D_80327264)`, then sets `addiu $s3, $zero, 0x7B`, `addiu $s7, $zero, 0x48`, `lui/addiu $s5, D_80327250`, `move $s1, $zero`, `addiu $s4, $zero, 2`, and `lw $s2, 0x44($sp)` (an uninitialized row local). Inside the loop, `$s7` (`0x48`) is passed once to `func_802CB730` as `move $a3, $s7` and never modified.
- Hypothesis (unconfirmed in proprietary IDO source): under `ido-7.1 -O2`, writing `y = 0x48;` directly before the loop (or passing `0x48` as a literal) allows `uopt` to constant-propagate `0x48` into `addiu $a3, $zero, 0x48` inside the loop, dropping the `$s7` save/restore and shifting `$s0..$s6` stack offsets by 4 bytes. When `y` is instead initialized to a pre-loop call's constant argument (`y = 0x7E; drawTextAt(0x3C, y, D_80327264);`) and stepped before the loop (`y -= 0x36;`), `uopt` folds the step across the call into `addiu $s7, $zero, 0x48` before the loop and does not constant-propagate `y` into the loop.

The source change, and the measured result before and after (scores, the judge used):

All scores measured with `fast_judge.py` and confirmed byte-identical via `setup.py try` (`compile_and_diff`, revision `a49cd4a5063108434886`):

1. Saved best (uninitialized `c48` local, `0x58` frame vs target `0x48`, `for` with `if (sp44 == 0)`): **412**.
2. Clean faithful rewrite (`y = 0x48;`, `D_80327250[sp44][var_s1]`, `if (sp44 != 0) continue;`, `var_s3 += func_8021E83C(...) + 5`): **524** (0 regalloc diffs, `$s0..$s6` exact, only `addiu $a3, $zero, 0x48` in-loop vs target `addiu $s7, $zero, 0x48` pre-loop).
3. Step `y` from `drawTextAt`'s constant (`y = 0x7E; drawTextAt(0x3C, y, D_80327264); var_s3 = 0x7B; y -= 0x36;`): **524 -> 0** (byte-identical).
4. Implemented as Rust-only `decomp-repair` family `ido_preloop_call_const_step` (PR RetroReversing/decomp-repair#3772); `decomprepair propose ... --only ido_preloop_call_const_step` on the score-524 seed emits two children (`y = 0x3C; ... y += 0xC;` and `y = 0x7E; ... y -= 0x36;`), both verified at **0** under `fast_judge.py`.

Failed experiments that would otherwise be repeated:

- `y = 0x48;` as `u8`, `s16`, `const s32`, `register s32`, local `struct { s32 x, y; }`, `y += 0`, `y = y`, `else { y = 0x48; }`, `do { ... y -= 0x12; } while (0)`, `for (j = 0; j < 2; j++) { ... y -= 0x12; break; }`, and `y = 0x7E; drawTextAt(...); y = 0x48;` all compiled identically to **524** (`uopt` still constant-propagated `0x48`).
- `ido-5.3 -O2` and `ido-7.1 -O3` on the score-524 seed also scored **524**; `ido-7.1-ncc -O2` scored **758**.
- A dead-branch blocker inside the loop (`k = 0; ... else if (k) { y = 0; }`) kept `addiu $s4, $zero, 0x48` before the loop with 0 extra instructions (**105**), but inflated `y`'s loop-depth priority above `2`, `D_80327250`, and `arg0`.

What is controlled evidence and what is one function:

- One function (`func_802CA7AC` / `drawDeleteSaveScreen`): the 524 -> 0 transition is a single-edit controlled comparison on the same clean source (`drawTextAt(0x3C, 0x7E, ...); var_s3 = 0x7B; y = 0x48;` vs `y = 0x7E; drawTextAt(0x3C, y, ...); var_s3 = 0x7B; y -= 0x36;`). Sibling `func_802CA8E4` has the same `drawTextAt(..., 0x6A, ...)` + pre-loop `addiu $s6, $zero, 0x48` pattern.
