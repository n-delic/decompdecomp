---
title: IDO 7.1 NCC C++ subobject array member and inline method preserve addiu $s3, $s0, 0xf0 across a call
kind: finding
compiler: ido-7.1-ncc -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-21
---

### Symptom and compiler

`func_8028B070` (`updateFallingParts`) in `aero-fighters-assaul` (N64, 85 instructions), structural twin of `updateSlotTrajectories` (`func_8029F24C`). Originally tracked under the project default `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712` (saved best score 471 with a local `var_fs0 = 2.0f` workaround because C `cfe` folds `2.0f * x` to `add.s`).

After switching to `ido-7.1-ncc -O2` (same flags) and adapting `updateSlotTrajectories`'s clean `for` + `continue` loop:
- Target emits `addiu $s3, $s0, 0xf0` before `jal copy_matrix` and `sb $s6, 0xac($s3)` after it, using 8 saved registers (`$s0..$s7`), a `0xA0` frame, and `mtx` at `sp+0x60` (`$s7`).
- A stepped byte-pointer loop (`for (i = 0, entry = obj; i < 15; i++, entry += 0x11C)`) with `sub = entry + 0xF0; copy_matrix(sub + 4, mtx); *(s8 *)(sub + 0xAC) = 1;` scored **531**: `edgcpfe`/`uopt` folded `0xF0 + 0xAC` into `sb $s5, 0x19c($s0)`, eliminating `$s3`, shrinking the frame from `0xA0` to `0x98`, shifting `mtx` to `sp+0x58` (`$s6`), and shifting `$s3..$s6`.

### Source change and measured result

All scores measured with `fast_judge.py --toolchain ido-7.1-ncc` and confirmed byte-identical (`score 0`) in the live app via `suggest` (`updateFallingParts: matched; 85 instructions; saved historical score 0`):

1. **Switch compiler to `ido-7.1-ncc` with `updateSlotTrajectories`-style `for` + `continue` and `2.0f * ...`** (`cand1.c`): **531** (all 85 instructions match in logic and float order; only `addiu $s3, $s0, 0xf0` folded into `0x19c($s0)` and the resulting frame/`$s` shift).
2. **Express the `0x11C`-strided subobject array at offset `0xF0` as a C++ struct member `Sub subs[15]` inside `Obj` (taking `Obj *obj` as parameter) and call `obj->subs[i].setMatrix(mtx)` (an `inline` member method on `Sub`), while keeping `vec = (u8 *)obj + i * 0xC`** (`cand8a.c`): **531 -> 0 (byte-identical)**, with zero scaffolding.

Hypothesis (not confirmed in compiler source): under `ido-7.1-ncc` (`edgcpfe`), calling an inline member method on an indexed struct array member `obj->subs[i].setMatrix(mtx)` preserves the subobject `this` pointer (`addiu $s3, $s0, 0xf0`) across `jal copy_matrix` rather than folding `0xF0 + 0xAC` into the strength-reduced loop base `$s0`, whereas pointer arithmetic on a stepped `u8 *entry` local folds `0xF0 + 0xAC` even through a free `static inline` helper or cast `((Sub *)(entry + 0xF0))->setMatrix(mtx)`.

### Failed experiments (all under `ido-7.1-ncc -O2`)

- Free `static inline void set_sub(u8 *sub, f32 *mtx)` (`cand2_inline.c`): **531** (still folds `0xF0 + 0xAC` to `0x19c($s0)`).
- Typed `struct Sub *sub = (struct Sub *)(entry + 0xF0);` (`cand3_struct.c`): **531** (still folds to `0x19c($s0)`).
- Cast method call `((Sub *)(entry + 0xF0))->setMatrix(mtx);` on stepped `u8 *entry` (`cand5_cpp.c`): **531** (still folds to `0x19c($s0)`).
- `Obj *obj = (Obj *)arg0;` local instead of `Obj *obj` parameter (`cand6_obj.c`): **521** (preserves `addiu $s3, $s1, 0xf0`, but frame grows to `0xA8` and `mtx` shifts to `0x64($sp)`).
- Indexing `obj->pos[i][0]`/`obj->vel[i][0]` directly instead of `vec = (u8 *)obj + i * 0xC` (`cand7_obj_param.c`): **355** (exact `0xA0` frame and `sp+0x60`, but `$s2..$s7` permuted because `&mtx` colors to `$s4` instead of `$s7`).
- `if (obj->subs[i].flag >= 0)` without `continue` (`cand8c.c`): **255** (rotates hoisted loop constants `1, 0xC, 0xF` across `$s4..$s6`).

### Permuter family

Implemented in Rust-only `decomp-repair` family `cpp_subobject_array_method`, which rewrites a stepped `for (i = 0, entry = obj; i < N; i++, entry += STRIDE)` loop containing `sub = entry + BASE; callee(sub + K, ...); *(T *)(sub + M) = VAL;` into `struct __RepairSub` / `struct __RepairObj` with `subs[N]` and an `inline` member method (`531 -> 0` on `func_8028B070`).

### Scope of evidence

Single function (`func_8028B070` / `updateFallingParts` in `aero-fighters-assaul`) with controlled ablations under `ido-7.1-ncc -O2`.
