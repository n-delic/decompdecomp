---
title: IDO 7.1 NCC static inline helper around a repeated vertex-call run fixes $s0/$s1 allocation and keeps f32 arg3 in $f20
kind: finding
compiler: ido-7.1-ncc -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
families: [repeated_call_inline_helper]
date: 2026-12-14
---

### What the function looked like

`func_8029EB14` in `aero-fighters-assaul` (134 instructions, N64, originally tracked under the project default `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`).

The saved best (score **55**, 11 register-only rows) used `arg3 = arg3_in;` parameter-copy scaffolding to keep `arg3` in `$f20` and had two remaining mismatches:
1. 1 row: `mul.s $f8, $f14, $f6` (target: `arg2` first, indirect load `M2C_FIELD(arg0, f32 *, 0x2E4)` second) vs `mul.s $f8, $f6, $f14` under C `cfe` (`ido-7.1`).
2. 10 rows: `$s0` / `$s1` swapped between `temp_ft5 = (s32) -arg3` (target `$s0`, ours `$s1`) and `temp_ft0 = (s32) arg3` (target `$s1`, ours `$s0`) across the four consecutive `func_8021F35C(...)` quad-vertex calls.

### The source change and measured result

All scores measured with `fast_judge.py` and confirmed byte-identical (`score 0`) in the running app via `suggest`:

1. **Switch compiler to `ido-7.1-ncc` (same flags) with `#ifdef __cplusplus extern "C" { #endif` and explicit `(f32 *)(arg0 + 0xC0)` cast** (`55 -> 50`):
   - Eliminated the `mul.s` operand-order diff (`edgcpfe` preserves source operand order; see `ido71-ncc-float-mul-source-order.md`), leaving only the 10 `$s0`/`$s1` rows.
2. **Extract the 4-call `func_8021F35C` quad sequence into `static inline void draw_quad(f32 sz, s32 a)` with inline `(s32)-sz` / `(s32)sz` and drop `arg3 = arg3_in;`** (`50 -> 0`, and `1950 -> 0` from the clean no-copy source):
   - Passing `arg3` into the `static inline` helper creates a local parameter web that `uopt` keeps in callee-saved `$f20` without any `arg3_in` copy scaffolding.
   - Inlining `(s32)-sz` and `(s32)sz` inside the helper flips `uopt`'s `$s0`/`$s1` coloring so `(s32)-sz` takes `$s0` and `(s32)sz` takes `$s1`.

Implemented as the Rust-only `decomp-repair` family `repeated_call_inline_helper` (`RetroReversing/decomp-repair#3323`), verified with `decomprepair propose --arch mips --only repeated_call_inline_helper` + `fast_judge.py`:
- From `base_ncc` (score **50**): emits 3 candidates, child 2 scores **0**.
- From `no_copy_ncc` (score **1950**): emits 2 candidates, child 1 scores **0**.

### Failed experiments

Under `ido-7.1-ncc -O2` (all **50** or worse):
- Dropping `arg3 = arg3_in;` without the inline helper: **1950** (`$a3` spilled to `0x4c($sp)`, frame `-0x40` vs `-0x48`).
- Inlining `(s32)-arg3` / `(s32)arg3` directly into `func_8021F35C`, swapping declaration order of `temp_ft5`/`temp_ft0`, declaring at first use, hoisting `temp_ft0 = (s32)arg3` earlier, `register s32`, `u32 temp_ft0`, single-call `static inline add_vtx(...)`: all **50**.
- Wrapping the first `func_8021F35C` call in `do { ... } while (0)`: **1497** (frame `-0x68`).
- Reusing `arg0` for `temp_ft5`: **1597**; `s16` temps: **875**; `-O3`: **1939**; `-g3`: **700**; `-mips1`: **3720**.
- Under `ido-5.3 -O2`: **55** (same as `ido-7.1`).

### Scope of evidence

One function (`func_8029EB14` in `aero-fighters-assaul`) with controlled single-step measurements (`55 -> 50 -> 0` and `1950 -> 0`). Hypothesis on IDO 7.1 NCC (`edgcpfe` + `uopt`): inlining a `static inline` helper taking an `f32` parameter materializes a local parameter web that `uopt` allocates to `$f20` and colors its derived `(s32)-sz` / `(s32)sz` CSE webs into `$s0` / `$s1` in source order.
