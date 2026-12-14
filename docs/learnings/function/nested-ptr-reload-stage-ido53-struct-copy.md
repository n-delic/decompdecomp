---
title: nested ptr reload stage and IDO 5.3 struct-copy $at/$t1 idiom
kind: function
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: observation
date: 2026-12-14
---

## Function & Compiler Profile

- **Project / Function**: `aero-fighters-assaul` (N64), `func_802C9734` (99 instructions, saved best score 100 under the project's default `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`).
- **Actual compiler**: `ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`.
- **Symptom**: Only 20 register-allocation rows differed:
  1. Two reloads of `arg0->0x70` (before storing `5` to `+0x7168` and before `copy_matrix(ptr + 0x4DD4, sp48)`) used `$v0` in the target (`lw $v0, 0x70($s0)`), whereas the inline nested dereference `(*(s32 **)((s8 *)arg0 + 0x70))` allocated `$t8` and `$a0`.
  2. The 7-word struct copy `sp24 = D_80326ED4;` used `$t8` (source pointer) with alternating copy registers `$at` and `$t1` in the target, whereas `ido-7.1 -O2` allocated `$t0` and `$t9` (and never uses `$at` for struct-copy loads/stores).

## Source Change & Measured Result

- **Change**: Replaced one of the two unused frame fillers (`s32 __repair_unused_frame_3;`) with `void *p;` (preserving the `0x88` stack frame and `sp24` at `0x24($sp)`) and staged the reload `p = *(void **)((s8 *)arg0 + 0x70);` immediately before the `0x7168` store and `copy_matrix` call (leaving `func_802AFFF8` and `func_803036F8` inline).
- **Measured scores (`fast_judge.py` and app judge)**:
  - Saved best under `ido-7.1 -O2`: `100`
  - Saved best under `ido-5.3 -O2`: `105`
  - Staged `void *p` under `ido-7.1 -O2`: `95` (both `lw $v0, 0x70($s0)` sites and `lui $t8` match; only the `ido-5.3` `$at/$t1` struct-copy idiom remains)
  - Staged `void *p` under `ido-5.3 -O2`: `0` (exact match, applied via `compiler_experiments` + `suggest`)
- **Automated repair**: Implemented as Rust-only family `nested_ptr_reload_stage` in `RetroReversing/decomp-repair` (PR #3351); verified `decomprepair run nested_ptr_reload_stage` emits child 1 scoring `0` directly from the saved best under `ido-5.3`.

## Failed Experiments

- Switching all callee prototypes from `s32` to `void`: unchanged (`100`).
- Typing `arg0` and `arg0->unk70` as nested structs: unchanged (`100`), or `400` when changing hex float constants to `f32` prototypes.
- Staging `p` inside scoped blocks `{ void *t70 = ...; ... }` without replacing a filler: `119` / `109`.
- Declaring `void *p;` while keeping both unused frame fillers: frame grew to `0x90`, shifting `sp24` to `0x2c($sp)` (`109`).
- Staging `p` for `func_803036F8` as well: regressed from `95` to `110` on `ido-7.1`.
- Changing `Blk7` from `s32 w[7]` to `f32 w[7]` or `f32 sp24[7]` or 7 fields: unchanged (`95` on `ido-7.1`).
- Trying `ido-7.1 -O2 -g3` (`255`) or `ido-7.1 -O3` (`95`).

## Scope of Evidence

- **One function**: `func_802C9734` in `aero-fighters-assaul` (hypothesis for IDO register allocation is unconfirmed in IDO's proprietary source).
- **Diagnostic takeaway**: In N64 IDO functions, a struct copy using `$at` as one of its alternating load/store temporaries (`lw $at, ($t8)` / `sw $at, ($v0)`) is a strong fingerprint of `ido-5.3 -O2` rather than `ido-7.1 -O2`.
