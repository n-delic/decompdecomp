---
title: IDO -O3 IPRA passes static libultra _bnkfPatchInst's 3rd arg in $a3 (skipping $a2) and preserves $t3-$t5 for alBnkfNew
kind: function
compiler: ido-7.1 -O3 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-21
---

### Symptom and compiler

A 59-instruction N64 libultra function (`_bnkfPatchInst`, `func_80236D40` in `aero-fighters-assaul`) stalled at score **430** across 62 attempts / 6 agents / 212 automatic repair trials under the project default (`ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`).

Two caller/callee clues in the assembly identified IDO `-O3` interprocedural register allocation (IPRA) in `bnkf.c`:
1. The sole caller (`alBnkfNew`, with `_bnkfPatchBank` inlined) keeps `$t3`, `$t4`, and `$t5` live across `jal`, and passes arguments in `$a0`, `$a1`, and `$a3` without setting `$a2`.
2. The target callee never touches `$t3`-`$t5`, overwrites `$a2` immediately as a scratch register (`or $a2, $t9, $zero`) with no `sw $a2, 8($sp)` home store, and reads the 3rd argument (`table`) from `$a3`.

### Source change and measured result

Writing libultra `bnkf.c` with `static` helpers (`_bnkfPatchWaveTable`, `_bnkfPatchSound`, `static void func_80236D40(ALInstrument *inst, s32 offset, s32 table)`, `static void _bnkfPatchBank`) and the caller `void alBnkfNew(ALBankFile *f, u8 *table)` in the same translation unit, compiled with **`-O3`** (`ido-7.1 -O3 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712` or `ido-5.3 -O3 -mips2 -G 0 -non_shared`):

- **Saved best** (`ido-7.1 -O2`, standalone 4-arg `(void *, s32, s32, long long)`): **430** (`fast_judge.py` and app judge; extra `sw $a2, 8($sp)` and `lw $t7, 0x14($sp)`, 42 regalloc rows).
- **Full `bnkf.c` TU with `static` callee + caller `alBnkfNew`** (`ido-7.1 -O3` and `ido-5.3 -O3`): **0 (byte-identical)** in `fast_judge.py` and applied via `suggest` in the app (`matched`, score 0).

### Failed experiments (standalone callee without caller in TU)

- Standalone inlined `_bnkfPatchInst(ALInstrument *, s32, s32, s32)` (`ido-7.1 -O2` and `ido-5.3 -O2`): **1795** (spills `$s0` and emits `sw $a2, 0x10($sp)`).
- Standalone `_bnkfPatchInst` with `static` `_bnkfPatchSound`/`_bnkfPatchWaveTable` (`ido-7.1 -O3` and `ido-5.3 -O3`, without `alBnkfNew`): **715** (eliminates the `$s0` spill, but still emits `sw $a2, 8($sp)` and allocates `$t3`-`$t5`).
- Changing the saved best's signature to `(void *, s32, s32, s32)` or `(void *, s32, long long)` (`ido-7.1 -O2`): **530** (adds `sw $a3, 0xc($sp)`).

### Scope of evidence

Single-function verification on libultra `bnkf.c` (`_bnkfPatchInst` / `alBnkfNew`), extending the IDO `-O3` IPRA findings (`ido-o3-ipra-static-leaf-regalloc`, `ido-o3-ipra-static-float-arg-a0-f12`) to skipped-`$a2` / `$a3` integer argument passing. Not a single-function `decomp-repair` C-rewrite family because the register constraints come from the caller in the same translation unit.
