---
title: IDO 7.1 ldiv struct-by-value return and global fixup folding (L'Ecuyer RNG)
kind: function
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-21
---

### What the function looked like
- `aero-fighters-assaul` `func_8023499C` (85 instructions, IDO 7.1 `-O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`).
- Classic L'Ecuyer combined multiplicative congruential generator calling `ldiv` twice (`53668` / `52774`), updating two `s32` state globals (`gRandState1`, `gRandState2`), and returning `(f32)(z - 1) / gRandNormDivisor`.
- Under MIPS O32, `ldiv` returns an 8-byte `ldiv_t` struct (`struct { s32 quot; s32 rem; }`) via a hidden pointer in `$a0` (`addiu $a0, $sp, 0x20`), shifting `numer` into `$a1` and `denom` into `$a2`.
- m2c did not know `ldiv` returns a struct by value, so it emitted a 4-argument call `ldiv(&sp20, gRandState1, 0xD1A4, &gRandState1)` (with a stray `$a3` argument) and separate `s32 sp20; s32 sp24;` locals (or in the saved best, a 40-byte `m2c_initial_frame` union with `view_sp20` / `view_sp24`).

### Source change and measured results
- Saved best (m2c union + bogus `extern short gRandState1;` / `extern volatile int gRandState2;`): score **381**.
- Rewriting `ldiv` to the standard C struct-by-value prototype `typedef struct { s32 quot; s32 rem; } ldiv_t; ldiv_t ldiv(s32, s32);` alone on the m2c draft (keeping m2c's `temp_t0`, `temp_t6`, `var_v0` locals): score **2690** (`fast_judge.py`) — frame `0x38` vs target `0x28` because IDO 7.1 `-O2` allocates stack homes for the extra locals and reloads `lui $at, %hi(gRandState1)` on each store.
- Combining the `ldiv_t` struct-return rewrite with folding m2c's `temp = expr; G = temp; [var = temp;] if (temp < 0) { [var = temp + K; G = var; | G = temp + K;] }` into `G = expr; if (G < 0) { G += K; }` and dropping the dead locals (`temp_t0`, `temp_t6`, `var_v0`): score **0 (byte-identical)** on `fast_judge.py` and confirmed matched in the app (`rev 565750ed0d3a21e1b46d`, `case_id=51539608791`).
- Automated in Rust-only `decomp-repair` family `ldiv_struct_return` (`RetroReversing/decomp-repair#3755`), which emits both the standalone `ldiv_t`/`div_t` rewrite and the combined child with folded global-fixup temporaries; running `decomprepair run ldiv_struct_return` directly on the m2c draft of `func_8023499C` reaches **0** in one step.

### Failed experiments not to repeat
- Passing `s32 q[2]` as an explicit pointer argument (`ldiv(q, ...)`): always inflates the frame to `0x30` vs `0x28` and shifts `q` to `0x28($sp)` instead of `0x20($sp)`.
- Typing `gRandState1` as `s16` with `& 0xFFFF` masks or adding a `s32 *p = &gRandState1` local pointer: produces wrong load/store widths (`lh`/`sh`) or extra frame slots (`1546`–`2578`).

### Scope of evidence
- Verified on one IDO 7.1 `-O2` function (`func_8023499C`, 85 instructions) and unit-tested for `ldiv` (plain `spXX` and `m2c_initial_frame` union views) and `div` (`div_t`).
