---
title: IDO 7.1 -O2, an extern array's peeled unrolled loop drops redundant lui $at once defined in the unit
kind: function
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-21
families: [extern_array_tentative_definition]
---

What the function (or case) looked like and the exact compiler and flags:

- An N64 flight-shooter setup function (`func_802931D0`, 164 instructions) built with `ido-7.1 -O2 -mips2 -G 0
  -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`. It fills a 255-float table `D_80347DA0[255]` via
  `powFloatInt(f, 3) * 1.0f` and normalises it in a second loop (`D_80347DA0[i] = D_80347DA0[i] / D_80347DA0[254];
  D_80347DA0[i] = D_80347DA0[i] * 255.0f;`), then sets up logo sprites and returns `1`.
- Because `255 % 4 == 3`, IDO uopt unrolls the normalisation loop by 4 and peels the first three iterations (`[0]`,
  `[1]`, `[2]` at `D_80347DA0`, `D_80347DA4`, `D_80347DA8`).
- The saved best (score 540) had two wrong callee signatures (`func_802AFFF8` given 3 args instead of `(void *, f32)`
  with `8.0f`, and `initCompanyLogoSprites` given `last = D_80347DA0[254]` instead of `arg0`). Fixing those two
  signatures brought the score to **370** with only one real mismatch left: in the peeled `[0]`/`[1]` iterations, our
  compile emitted an extra `lui $at, %hi(D_80347DA4)` before `lwc1 $f18, %lo(D_80347DA4)($at)`, whereas the target
  reused `$at = %hi(D_80347DA0)` for `D_80347DA4` and hoisted `lwc1 $f18, %lo(D_80347DA4)($at)` ahead of `div.s` (still
  reloading `lui $at, %hi(D_80347DA8)` for `[2]`).

The source change, and the measured result before and after (scores, the judge used):

- Fixing the two callee signatures (`func_802AFFF8(*(void **)((s8 *)arg0 + 0x74), 8.0f)` and
  `initCompanyLogoSprites(arg0)`, dropping `last`): **540 -> 370** (`fast_judge.py`).
- Changing `extern f32 D_80347DA0[255];` to the tentative definition `f32 D_80347DA0[255];` (no other change):
  **370 -> 0** in `fast_judge.py` and verified byte-identical in the app's `compile_and_diff` (revision
  `6f565aa99b8ac6a79804`).
- Controls measured in `fast_judge.py` from the 370 candidate:
  - `f32 D_80347DA0[255];` (tentative definition): **0**
  - `static f32 D_80347DA0[255];`: **0**
  - `f32 D_80347DA0[256];`: **0**
  - `extern f32 D_80347DA0[256];`: **370**
  - `f32 D_80347DA0[255] = {0};` (`.data` initializer): **600**
- The new Rust-only `decomp-repair` family `extern_array_tentative_definition` drops `extern` from a sized global array
  declaration (`extern T A[N];` -> `T A[N];`) when the function subscripts it (writes to a subscript or reads at least
  two distinct subscripts), complementing `extern_record_tentative_definition`.

Failed experiments that would otherwise be repeated:

- Testing other IDO toolchains on the 370 candidate (`extern f32 D_80347DA0[255];`): `ido-7.1-ncc` scored 2281,
  `ido-6.0-tables4` scored 4370, `ido-5.3-cxx` scored 370 (same `lui $at, %hi(D_80347DA4)` diff).
- Adding a zero initializer (`f32 D_80347DA0[255] = {0};`) regressed to 600.

What is controlled evidence and what is one function:

- One function, verified in the app; the single edit (`extern` removed from `D_80347DA0[255]`) was judged in isolation
  from the 370 candidate alongside the `static`, `[256]`, `extern [256]`, and `= {0}` controls.
- Hypothesis (not confirmed in IDO source, which is proprietary): `as1` gives a TU-defined `.bss`/`.comm` array 8-byte
  alignment and therefore knows that `+0` and `+4` share the same `%hi` page, allowing it to reuse `$at` for `+4` and
  hoist the load before `div.s` while still reloading `$at` for `+8`.
