---
title: IDO 7.1 NCC matrix rotation: float-mul source order, used-array frame pad, and same-line call scheduling
kind: function
compiler: ido-7.1-ncc -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

A 254-instruction 4x4 matrix axis-rotation routine (`mtxRotateAxis`, `x`/`y`/`z` switch cases computing a 16-float
temporary matrix and copying it back) in an N64 flight game built with IDO 7.1 (`-O2 -mips2 -G 0 -non_shared
-Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`). Its 97%-similar matched neighbour (`math_mtx4RotateAxis`) matched
under C (`ido-7.1`), but `mtxRotateAxis` had `mul.s $fDst, $fVar, $fMem` (variable factor first) in all 48
multiplies, whereas `ido-7.1` cfe always emitted the indirect load first on the second term of each `+`/`-`
expression (score 140, 24 `mul.s` register-order rows + 2 load-order rows at the `angle + 1.57079637f` call).

The source change, and the measured result before and after (scores, the judge used):

1. **Adapt from matched neighbour + fix call signature (`372/512 -> 140`, app judge under `ido-7.1`):** Dropped the
   stray second argument on `sinf(angle)` / `sinf(angle + D_80342A6C)`, removed `volatile` on the `u8 axis`
   parameter, restored sequential `result[0..15]` assignment order, and sized the frame to `0x70`.
2. **Switch compiler driver to `ido-7.1-ncc` (`140 -> 169`, standalone app judge):** Wrapped declarations in
   `#ifdef __cplusplus extern "C" { #endif` and compiled with `ido-7.1-ncc` (same flags). All 24 `mul.s`
   operand-order diffs disappeared immediately (edgcpfe preserves `var * indirect_load` source order where cfe
   reorders; see `ido71-ncc-float-mul-source-order.md`). The score rose temporarily to 169 only because edgcpfe
   dropped the unused `s32 pad[2];` local (frame `0x68` vs `0x70`).
3. **Pad the used stack array (`169 -> 20`, standalone app judge):** Replaced `s32 pad[2]; f32 result[16];` with
   `f32 result[18];`, restoring the `0x70` frame and leaving only 2 differing instructions:
   `lwc1 $f6, %lo(D_80342A6C)($at)` before `lwc1 $f14, 0x74($sp)`.
4. **Join both `sinf` calls onto one line (`20 -> 0`, standalone app judge + `compiler_experiments` + `suggest`):**
   `sinAngle = sinf(angle); cosAngle = sinf(angle + 1.57079637f);` on the same source line changed IDO `as1`'s
   line-bounded scheduling so the `.rodata` float load preceded the stack reload of `angle`, matching byte-for-byte
   (254/254 instructions, score 0).

Failed experiments that would otherwise be repeated:

- Under `ido-7.1` cfe: swapping `cosAngle * mtx[i]` to `mtx[i] * cosAngle`, using `f32 *mtx` indexing, and
  compiling with `ido-5.3` all left the 24 `mul.s` operand swaps unchanged (140 or 590).
- Under `ido-7.1-ncc` for the remaining 2 load-order rows (score 20): swapping `1.57079637f + angle` (25, flipped
  `add.s`), `static const` (20), `static inline` helper (20), `extern f32 D_80342A6C[]` (20), local constant (218),
  and `angle += 1.57079637f` (140) all failed to swap the two `lwc1` loads; only putting both calls on one line
  reached 0.

What is controlled evidence and what is one function:

The `ido-7.1` vs `ido-7.1-ncc` multiply-order difference is already controlled in `tests/test_n64_ido71_ncc.py`.
The `f32 result[18]` frame pad under edgcpfe and the same-line call scheduling fix are one-function evidence on
`mtxRotateAxis`.
