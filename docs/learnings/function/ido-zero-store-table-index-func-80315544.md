---
title: IDO 7.1 -O2 zero-store table index (andi $t9, $zero, 0xFF) and local frame offset (func_80315544)
kind: function
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-21
---

## Case
- Project: `aero-fighters-assaul` (N64), `func_80315544` (136 instructions, boss phase-transition handler immediately after matched `advanceBossPhase`).
- Compiler & flags: `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712` (no profile change).
- Saved best (score **435**): 23 regalloc, 4 reordered, 1 missing (`addu $t0, $t0, $t9`). The target emitted `andi $t9, $zero, 0xff`, `sb $t8, 0xdb8($a0)`, `sb $zero, 0xdba($a0)`, `addu $t0, $t0, $t9`, `lbu $t0, %lo(D_8032B594)($t0)`, whereas m2c decompiled the lookup as `D_8032B594[0 & 0xFF]` before `arg0[0xDBA] = 0U;`.

## Source change and measured results (`fast_judge.py` / app `compile_and_diff`)
1. **Move `arg0[0xDBA] = 0U;` before the `D_8032B594` lookup and index `D_8032B594[arg0[0xDBA]]`** instead of `D_8032B594[0 & 0xFF]` (isolated on saved best): **435 -> 120** (all 4 reordered rows and 1 missing row eliminated; 24 regalloc rows remaining).
   - Hypothesis (not traced in IDO source): IDO 7.1 `-O2` propagates the known `0` stored to `u8` field `arg0[0xDBA]` into the subscript while keeping `andi $t9, $zero, 0xFF` and `addu` before the `lbu`; a literal `0 & 0xFF` is constant-folded away, dropping both instructions and shifting temporary registers.
2. **Strip `do { } while (0)` fences and redundant m2c temporaries (`temp_t0_1`, `temp_t0_2`, `temp_v1`), use `f32 sp2C[4][4]`, and use real callee prototypes (`2000.0f`/`1500.0f`)**: **120 -> 4** (0 regalloc/order/insn diffs; only 4 stack rows `-0x68`/`0x28($sp)` vs `-0x70`/`0x2C($sp)`).
3. **Declare `u8 phase;` before `f32 sp2C[4][4];`** (matching sibling `advanceBossPhase`): **4 -> 0** (byte-identical; verified in app, `case_id=51539608817`).
   - Note: `f32 sp2C[4][4]; s32 pad;` placed `sp2C` at `0x30($sp)` (score **2**) because IDO allocates locals top-down from the frame top.

## Failed experiments
- Earlier agents' `D_8032B594[0]` (1065), `u8 idx = 0; D_8032B594[idx]` (605), and `D_8032B594[(u8)(arg0[0xDB8]-2)]` (640) failed because IDO folds constant locals and reads live memory for non-zero expressions.
- `f32 sp2C[4][4]; s32 pad;` (declared after the matrix): score **2** (`0x30($sp)` instead of `0x2C($sp)`).

## Controlled evidence vs single function
- Single-function verified match (`aero-fighters-assaul/func_80315544`, 435 -> 120 -> 4 -> 0) and isolated before/after proof on `best.c` (435 -> 120).
- Implemented as Rust-only `decomp-repair` family `zero_store_table_index` (`RetroReversing/decomp-repair#3781`), verified with `decomprepair propose` (1.9 ms) and `cargo test --release --lib` + `--test registry`.
