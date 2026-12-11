---
title: IDO 7.1 NCC drops non-volatile unused scalar frame padding (__repair_unused_frame_0)
kind: finding
compiler: ido-7.1-ncc -O2 -mips2 -G 0 -non_shared -Wab,-r4300_mul
evidence: verified
date: 2026-12-11
---

What the function (or case) looked like and the exact compiler and flags:

A 113-instruction N64 function (`func_802E9E44` in Aero Fighters Assault, whose immediate neighbor is a C++ virtual
method call with a `this`-adjustment thunk). Under the project's default `ido-7.1 -O2 -mips2 -G 0 -non_shared
-Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`, the saved best scored 10 with only two register-allocation rows:
`240.0f * *(f32 *)((s8 *)arg0 + 0xC8)` loaded `240.0f` (`lui/mtc1`) into `$f4` and the field (`lwc1`) into `$f18`,
whereas the target had `mtc1 $at, $f18` and `lwc1 $f4, 0xc8($s0)` (`mul.s $f6, $f18, $f4`). The saved best also
carried a non-volatile `s32 __repair_unused_frame_0;` local from `inferred_frame_reservation`.

The source change, and the measured result before and after (scores, the judge used):

- Compiling the same source (wrapped in `#ifdef __cplusplus extern "C" { #endif`) with
  `ido-7.1-ncc -O2 -mips2 -G 0 -non_shared -Wab,-r4300_mul` eliminated the two register-allocation rows immediately
  (matching `ido71-ncc-float-mul-source-order.md`), but raised the score from 10 to 17 (17 stack-offset rows,
  frame `-0xc0` vs `-0xc8`, standalone app judge) because `edgcpfe` dead-eliminates non-volatile unused locals
  that `cfe` keeps.
- Qualifying the unused scalar frame-padding local as `volatile` (`volatile s32 pad;` / `volatile s32 __repair_unused_frame_0;`)
  restored the `0xc8` stack frame and matched byte-identically: **17 -> 0** under `ido-7.1-ncc` (and **10 -> 0**
  from the `ido-7.1` saved best via `compiler_experiments` + `suggest`).
- Added Rust-only `decomp-repair` family `volatile_unused_frame_pad` (`RetroReversing/decomp-repair#2887`):
  `decomprepair propose ... --only volatile_unused_frame_pad` emits `volatile s32 __repair_unused_frame_0;` in
  1.1 ms and closes 17 -> 0 directly.

Failed experiments that would otherwise be repeated:

- Under `ido-7.1` (`cfe`), earlier attempts tried `f32 k240 = 240.0f;`, explicit field temps, commuted products, and
  local-repair families (all 10 or worse): `cfe` always canonicalizes `const * field` to `field * const`.
- Under `ido-7.1-ncc`, replacing `s32 __repair_unused_frame_0;` with a non-volatile 1-element array `s32 pad[1];`
  was also eliminated by `edgcpfe` (still score 17, frame `-0xc0`).

What is controlled evidence and what is one function:

One function (`func_802E9E44`, verified 10 -> 17 -> 0 with the app's standalone judge and applied via `suggest`);
the `edgcpfe` vs `cfe` float-multiply ordering matches `ido71-ncc-float-mul-source-order.md`.
