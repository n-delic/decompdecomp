---
title: IDO 7.1 `for` loop with `break` suppresses 4x unrolling and restores exact register order (35 -> 0)
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-14
---

### What the function looked like

A 16-instruction N64 slot-insertion routine (`aero-fighters-assaul` `func_802AB22C`, `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`) scans 40 word slots starting at `arg0 + 0x7050` for the first `0` entry, stores `arg1`, increments `*(u8 *)(arg0 + 0x70F0)`, and exits.

The saved best (score 35, 7 register-only rows) used m2c's backward-`goto` loop with a byte-stepped counter (`var_v1 = 0; ... var_v1 += 4; if (var_v1 == 0xA0) return; goto loop_1;`), a walked pointer cursor (`var_a2 = arg0; ... var_a2 = (unsigned char *) var_a2 + 4;`), and an early `return;` inside the `if`:
- Target registers: `$v1` = counter (0..0xA0 step 4), `$a2` = walked pointer (`arg0` step 4), `$v0` = limit (`0xA0`).
- Saved best registers: `$v0` = walked pointer, `$v1` = counter, `$a2` = limit (score 35).

### The source change, and the measured result

Rewriting the `goto` loop, walked pointer, byte-stepped counter, and early `return;` in one step into a counted `for (i = 0; i < 40; i++)` loop that exits via `break;` (instead of `return;`) dropped the exact judge score from **35 -> 0** (byte-identical, verified via `fast_judge.py` and `compile_and_diff` rev `ce05183b1bd790355c5c`):
- Both typed-struct indexing (`arg0->arr[i]`) and raw indexed `M2C_FIELD(((s8 *)arg0 + i * 4), s32 *, 0x7050)` scored **0** with `break;`.
- Automated in Rust-only `decomp-repair` family `goto_stride_loop_for_break` (`RetroReversing/decomp-repair#3265`), which rewrites the saved best (score 35) directly to score **0** in one child.

### Failed experiments

- Keeping `return;` inside `for (i = 0; i < 40; i++)`, `while (i < 40)`, or `do { ... } while (i < 40)` caused IDO 7.1 `-O2` to unroll the loop 4x (`addiu $v1, $v1, 0x10`, score **2870** for `s32`/`u32`, **1385** for `s16`, **1285** for `u8`). Because of this 35 -> 2870 cliff, any stepwise search that converts `goto` to `for` before converting `return;` to `break;` is pruned.
- Walking an explicit `s32 *p = arg0->arr; for (i = 0; i < 40; i++, p++)` with `return;` also unrolled (score **3390**).
- Reordering declarations, init statements, or declaring a separate limit local on the `goto` form stayed at **35–40**.

### Controlled evidence vs single function

Single-function measurement on `aero-fighters-assaul` `func_802AB22C`, confirmed across both `s32`/`u32` loop counters and across both struct-field and raw `M2C_FIELD` indexing (all four variants scored **0** with `break;` and **2870** with `return;`). The hypothesis that IDO 7.1's unroller declines loops exited by `break;` here is not yet confirmed in IDO source (closed-source compiler).
