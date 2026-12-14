---
title: IDO 7.1 loop guard-continue plus single-case switch controls hoisted constant order ($s3 vs $s2)
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-14
families: loop_guard_continue_switch
---

What the function (or case) looked like and the exact compiler and flags:

A 48-instruction N64 controller-update loop (`aero-fighters-assaul` `func_80223E48`, `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`) that checks a global connected mask, then iterates `i = 0..5` over six 28-byte (`0x1C`) channel records: if a record's active byte (`+0x18`) is non-zero, it checks whether the type byte (`+0x00`) equals `1` (calling a helper and returning `0` on failure) or otherwise logs an error and returns `0`. The target preheader materializes constant `1` into `$s3` **before** the loop bound `6` into `$s2` (`addiu $s3, $zero, 1; addiu $s2, $zero, 6`).

The source change, and the measured result before and after (scores, the judge used):

Measured with the app's exact judge (`fast_judge.py` and `compile_and_diff`, `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`):

- Natural `for (i = 0; i < 6; i++)` with nested `if (rec[i].active) { if (rec[i].type == 1) ... else ... }`: **score 30** — IDO hoists `6` into `$s3` first and `1` into `$s2` second (`addiu $s3, $zero, 6; addiu $s2, $zero, 1`).
- Nested `if (rec[i].active) { switch (rec[i].type) { case 1: ... break; default: ... } }` alone: **score 30** (same swapped hoist order).
- Flattened `if (!rec[i].active) continue;` with `if (rec[i].type == 1) ... else ...` alone: **score 60**.
- Saved best (`s32 limit = 6;` + `do { if (p[0x18] != 0) { if (p[0] == 1) ... } i++; p += 0x1C; } while (i != limit);`): **score 20** — `limit` took `$s2` and hoisted `1` took `$s3`, but `addiu $s2, $zero, 6` was emitted before `addiu $s3, $zero, 1`.
- **Combined edit** (`for (i = 0; i < 6; i++)` with `if (!active) continue;` followed by top-level `switch (type) { case 1: ... break; default: ... }`): **score 0 (exact match)**, verified both with a typed struct array (`gChannelRecords[i]`) and with a raw `char *p` pointer walk (`for (i = 0; i < 6; i++, p += 0x1C)`), with zero scaffolding.

Hypothesis (unconfirmed in IDO source): flattening the outer guard via `continue;` puts the `switch` dispatch at top-level loop depth, where IDO's `uopt` hoists the `case 1` constant into `$s3` ahead of the `for`-loop bound `6` into `$s2`. Implemented in `decomp-repair` as the Rust-only family `loop_guard_continue_switch`.

Failed experiments that would otherwise be repeated:

- Switching toolchains (`ido-5.3`, `ido-7.1-ncc`) or flags (`-O3`, `-O1`, `-g3`, `-mips1`, `-mips3`): none changed the `$s3=6, $s2=1` hoist order on the nested `for` form (30 on `-O2`/`-O3`, 400+ on others).
- Loop variants (`while (i < 6)`, `while (i != 6)`, `do ... while (++i < 6)`, `for (i = 0; i <= 5; i++)`, `for (i = 0; 6 > i; i++)`, `u32 i`, `1 == p[0]`, `p[0] == 1U`, `for (;;)` with `if (i == 6) break;`): all scored 30 (or worse).
- Local constant variables (`s32 one = 1;` alone -> 30; `one = 1; limit = 6;` -> 20, same preheader order as `limit = 6` alone; `s32 ret = 1;` -> 30).
- `if (!active) continue;` with `if (type == 1)` (60) or `if (type != 1)` (800).

What is controlled evidence and what is one function:

The interaction between `if (!guard) continue;` and `switch (expr) { case K: ... break; default: ... }` (neither alone improves the 30-point `for` form; together they reach 0 on both struct-indexed and pointer-walked variants) is controlled evidence on one function (`aero-fighters-assaul` `func_80223E48`).
