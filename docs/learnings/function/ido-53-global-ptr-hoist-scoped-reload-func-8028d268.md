---
title: IDO 5.3 global-pointer store hoist with scoped reload and struct-copy profile (func_8028D268)
kind: function
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-18
---

What the function (or case) looked like and the exact compiler and flags:

`func_8028D268` (232 instructions, N64 `aero-fighters-assaul`) was stuck at score 230 (46 register-only diffs) under the project default `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`. The target loaded `D_8032AA74` into `$t6` at the top of the prologue, stored it to `0($a0)` after three other field stores, loaded `0x7168($t6)` into `$t9`, copied a 28-byte struct (`D_803235A8`) to `0x34($sp)` using the IDO 5.3 `$at`/`$t2` register pair, and wrote three zero bytes (`0x1B4`, `0x1B5`, `0x228`) before `0x22C = 0xFFFF`. The saved best held `D_8032AA74` in a function-scope local `void *t6;`, which IDO allocated to `$v0` instead of `$t6`, shifting every subsequent temp register by one.

The source change, and the measured result before and after (scores, the judge used):

1. Controlled ablation on the saved best (`fast_judge.py`):
   - Hoisting `*(void **)arg0 = (void *)D_8032AA74;` to the top (removing `void *t6;`) and replacing `*(s32 *)((s8 *)t6 + 0x7168)` with a block-scoped reload `{ s8 *s = *(s8 **)arg0; *(s32 *)(arg0 + 0x58) = *(s32 *)(s + 0x7168); }` (so `D_8032AA74` allocates to `$t6`, `0x7168($t6)` lands in `$t9` without burning an extra temp, and `sp34` keeps its `0x34($sp)` slot): `230 -> 205` under `ido-7.1`, `230 -> 120` under `ido-5.3`.
   - Unchaining `*(u8 *)(arg0 + 0x228) = *(u8 *)(arg0 + 0x1B5) = 0;` into separate stores alone regressed `230 -> 320` on both compilers, but combined with the hoist+scoped reload scored `230 -> 115` under `ido-7.1` (leaving only the 23 register rows of the `$at`/`$t2` struct copy and downstream ring wrap) and `230 -> 0` (byte-identical) under `ido-5.3 -O2`.
2. Switched the per-function profile to `ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul` via `compiler_experiments` + `suggest`, recording `func_8028D268` as matched (score 0).
3. Added Rust-only `decomp-repair` family `ido_global_ptr_hoist_scoped_reload` (`RetroReversing/decomp-repair#3637`; verified on `best.c`: `230 -> 205` under `ido-7.1`, `230 -> 120` under `ido-5.3`).

Failed experiments that would otherwise be repeated:

- Inline `*(s32 *)(D_8032AA74 + 0x7168)` or `D_8032AA74->f7168` after intervening stores reloaded `D_8032AA74` (`630`–`1156`) because IDO conservatively assumes stores through `arg0` can alias the global.
- Direct `arg0->f58 = arg0->f0->f7168;` (after hoisting `arg0->f0 = D_8032AA74;`) forwarded `$t6` but burned `$t9`, shifting the load to `$t0` (`275` under `ido-5.3`).
- `const` qualification on `extern SubObj *const D_8032AA74;` did not prevent the reload (`630`).

What is controlled evidence and what is one function:

Controlled single-edit and combined ablation on `func_8028D268` under both `ido-7.1` and `ido-5.3` (`fast_judge.py`): baseline `230` vs hoist+scoped reload `205`/`120` vs unchain alone `320`/`320` vs combined `115`/`0`. Register-allocation mechanism explanation is a hypothesis (IDO compiler source unavailable).
