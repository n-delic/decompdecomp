---
title: IDO 5.3 s16 sign-extension fingerprint and for (i = 0; ; ) break loop scheduling
kind: function
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-11
families: for_init_break_loop
---

What the function (or case) looked like and the exact compiler and flags:

A 33-instruction N64 quarter-wave sine-table initializer (16 loop iterations calling `sinf(x)` with `x += pi/32` and storing `tbl[16] = 1.0f`) in a project whose default compiler is `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`.
The saved best under `ido-7.1` stalled at score 15 (3 register diffs on the `s16` loop counter increment):
target emitted `addiu $s0, $s0, 1; sll $t8, $s0, 0x10; sra $s0, $t8, 0x10`, whereas `ido-7.1` and `ido-7.1-ncc` both folded the `s16` sign-extension in place (`sll $s0, $s0, 0x10; sra $s0, $s0, 0x10`).
Checking the matched sibling function in the same translation unit (which prints the same 16-entry table) revealed it had matched with `ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul`, which emits `sll $t8, $s0, 0x10; sra $s0, $t8, 0x10` (0 register diffs).

The source change, and the measured result before and after (scores, the judge used):

Scored with the app's exact judge (`fast_judge.py` / `suggest`):
- Saved best under `ido-7.1`: score 15 (`addiu $v0, $s0, 1; sll $s0, $v0, 0x10; sra $s0, $s0, 0x10`).
- Plain `for (i = 0; i < 16; i++)` under `ido-7.1-ncc`: score 10 (`sll $s0, $s0, 0x10; sra $s0, $s0, 0x10`).
- Plain `for (i = 0; i < 16; i++)` under `ido-5.3`: score 60 (0 register diffs; prologue exact, only `slti` scheduled ahead of `addu` in loop body).
- `i = 0; do { tbl[i] = f(x); i++; x += step; } while (i < 16);` under `ido-5.3`: score 60 (0 register diffs; loop body 100% exact, only `move $s0, $zero` scheduled two instructions early in prologue).
- `for (i = 0; ; ) { tbl[i] = f(x); i++; x += step; if (i >= 16) break; }` under `ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul`: **score 0** (exact match, verified via `suggest` in the running app).

Failed experiments that would otherwise be repeated:

- Under `ido-7.1` and `ido-7.1-ncc`, no `s16`/`s32` loop form (`for`, `do`/`while`, `while`, pre/post-increment, cast in increment, `for (i = 0; ; )`) emits `sll $t8, $s0, 0x10; sra $s0, $t8, 0x10` (hypothesis: IDO 7.1 `ugen` reuses `$s0` in place for 16-bit sign-extension, whereas IDO 5.3 allocates a fresh `$t` register).
- Under `ido-5.3`, keeping the loop condition in the `for` header (`for (i = 0; i < 16; i++)`, `for (i = 0; i < 16; )`, `for (i = 0; i <= 15; i++)`) always schedules `slti` ahead of `addu` (score 60); using `do`/`while` or `while` with `i = 0` before the loop always schedules `move $s0, $zero` ahead of the hoisted `lwc1`/`addiu` preheader loads (score 60).
- Using `extern f32` for the float step constant instead of the float literal `0.09817477f` swapped `lui $s1` and `lui $at` (score 80).

What is controlled evidence and what is one function:

- Controlled observation across `ido-5.3`, `ido-7.1`, and `ido-7.1-ncc` on the same source: `sll $t8, $s0, 16; sra $s0, $t8, 16` is an `ido-5.3` codegen signature (confirmed by two functions in the same translation unit).
- The `for (i = 0; ; ) { ... i++; x += step; if (i >= 16) break; }` loop form combining `for`-header preheader placement with bottom-tested body scheduling is measured on one 33-instruction function (`60 -> 0` from both `for` and `do`/`while` forms) and generalized into `decomp-repair` family `for_init_break_loop`.
