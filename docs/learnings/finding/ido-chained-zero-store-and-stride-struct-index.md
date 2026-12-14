---
title: IDO 7.1 3-way chained zero-store prefix shifts $v0->$t0 and unlocks &gViModeTable[arg3] stride indexing
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-14
---

## Symptom and compiler

On `aero-fighters-assaul` `func_8022C838` (119 instructions, straight-line scheduler init derived from `osCreateScheduler`, `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`), the saved best (score **35**, 7 register-only rows) had two distinct mismatches:

1. **Constant `1` in `$v0` instead of `$t0` (4 rows):** `gRspLogRingValid = 1; gRspLogEnabled = 1; ... *(s16 *)(arg0 + 0) = 1;` materialized `addiu $v0, $zero, 1` instead of `addiu $t0, $zero, 1`, while `&gRspTaskPtrs` used `$v1` and `$v0` was unused in the target.
2. **Split register on `osViSetMode` table index (3 rows):** `osViSetMode(((arg3 * 5) << 4) + gViModeTable)` with `extern u8 gViModeTable[];` emitted `sll $t0, $t9, 2; addu $t0, $t0, $t9; sll $t1, $t0, 4` instead of using `$t1` for all three instructions (`sll $t1, $t9, 2; addu $t1, $t1, $t9; sll $t1, $t1, 4`).

## Source change and measured result

Neither edit improves the score alone; both are required together:

1. **Retype `extern u8 gViModeTable[];` to a `0x50`-byte struct array and index `&gViModeTable[arg3]`:**
   ```c
   typedef struct { u8 pad[0x50]; } OSViMode;
   extern OSViMode gViModeTable[];
   ...
   osViSetMode(&gViModeTable[arg3]);
   ```
   - `fast_judge.py` score alone: **35 → 70** (14 register rows).
   - Effect: IDO now emits the single-register multiply (`sll $t0; addu $t0; sll $t0`), and every `ugen` scratch register from `arg3 * 80` onward (`$t0, $t1, $t2, $t3`) is shifted down by exactly 1 from the target (`$t1, $t2, $t3, $t4`) because `uopt` did not reserve `$t0` for constant `1`.
2. **Chain the first three `s32 = 0` stores in reverse order:**
   ```c
   gRspTaskPending = *(s32 *)((s8 *)&gRspTaskPtrs + 0) = *(s32 *)((s8 *)&gRspTaskPtrs + 4) = 0;
   ```
   - With 2-way chain (`gRspTaskPtrs[0] = gRspTaskPtrs[1] = 0;`) + `&gViModeTable[arg3]`: score **85** (`1` moves `$v0` → `$v1`, `&gRspTaskPtrs` moves `$v1` → `$v0`, `ugen` advances `$t6` → `$t7`).
   - With 3-way chain (`gRspTaskPending = gRspTaskPtrs[0] = gRspTaskPtrs[1] = 0;`) + `&gViModeTable[arg3]`: score **0** (byte-identical, 119/119 instructions, confirmed via `compile_and_diff`, revision `46cfd2125492633942e9`).

Hypothesis (not confirmed in IDO source): in IDO 7.1 `-O2`, chaining `a = b = c = 0;` consumes an extra `uopt`/`ugen` temporary slot for the chained zero expression before `&gRspTaskPtrs` and `1` are colored, shifting `&gRspTaskPtrs` to `$v1` and constant `1` to `$t0`. Once `uopt` claims `$t0` for `1`, `ugen`'s round-robin ring (`$t6, $t7, $t8, $t9, $t0, $t1, $t2, $t3, $t4`) skips `$t0` after `$t9` and assigns `$t1, $t2, $t3, $t4` to `arg3 * 80`, `&gViModeTable`, `arg1`, and `arg2`.

## Failed experiments

- Toolchains and flags on `vimode.c` (`&gViModeTable[arg3]`): `ido-7.1 -O2/-O3/-mips3/-signed/-Wo,-loopunroll,0/-Wo,-force_load_store`, `ido-5.3 -O2/-O3`, `ido-7.1-ncc -O2/-O3` all scored **70**; `-O2 -g3` scored **1520**; `-O1` scored **7251**; `-mips1` scored **385**; `-G 4`/`-G 8` scored **6190**.
- Local constants (`s32`/`u32`/`s16`/`u16`/`s8`/`u8` `one = 1`, `register s32 one`), `s32 zero = 0`, `void *nullp = 0`, `OSSched` struct retype, `gRspTaskPtrs[2]` array/struct, `return func_8022D4EC()`, K&R prototype, reversing extern order, and 200 targeted `prove_chain.py` variants (including `constant_store_chain`, which only chains suffixes of a run and therefore dragged subsequent `s8` flag stores into the chain): all scored **70** or worse.

## Automation and scope

- Why existing `constant_store_chain` missed it: `constant_store_chain` only emits suffix chains (`run[first..min(len,8)]`) of a constant-store run (dragging trailing `s8` flag stores into the chain) and cannot emit the combined stride-struct retype (`&gViModeTable[arg3]`), which regresses 35 → 70 on its own.
- Automated in `decomp-repair` as a Rust-only family emitting prefix zero-store chains combined with stride-struct `extern u8 arr[]` retyping.
- Controlled evidence: each edit measured individually and combined on `func_8022C838` with `fast_judge.py` and verified byte-identical via `compile_and_diff`.
