---
title: IDO 7.1 daisy-chained read-back on consecutive constant stores avoids $a0 CSE and advances $t temp ring
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-18
---

## Case

`aero-fighters-assaul` `func_802206A0` (82 instructions, N64 display-list and render-state reset), compiled with `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`.

1. The saved best (score 340 on recheck; historical 200) had broken m2c pointer scaffolding around five display-list commands (including an uninitialized `temp_v0_3` read before assignment). Rewriting the five commands with the standard N64 GBI macro (`gRawWords(gDisplayListPtr++, w0, w1)` using block-scoped `Gfx *_g`) reproduced the exact `0x30` frame and matched the first 59/82 instructions byte-for-byte, leaving score **55** (11 register-only rows in the tail).
2. In the remaining 11 register rows, three consecutive `-1` stores (`gMaterialStateCache[9] = -1; gMaterialStateCache[10] = -1; gMaterialStateCache[11] = -1;`) allocated `-1` to `$a0` instead of `$t3`, and the following three constants (`gDisplayStateFlagsShadow = 0xFF0FFF`, `gRenderStateAllow = -1`, `gLastChanAuxByte = 0xFF`) landed in `$t3/$t4/$t5` instead of `$t6/$t7/$t8` (shifted by 3 registers).

## Source change and measured result

Hypothesis (not confirmed in proprietary IDO source): under IDO 7.1 `-O2`, three separate stores of the same constant `-1` let `uopt` CSE `-1` into its caller-saved CSE pool (`$a0`), leaving `ugen`'s `$t` ring at `$t3` for `0xFF0FFF`. Writing a daisy-chained read-back:

```c
gMaterialStateCache[9] = -1;
gMaterialStateCache[10] = gMaterialStateCache[9];
gMaterialStateCache[11] = gMaterialStateCache[10];
```

prevents `uopt` from CSE-ing `-1` into `$a0` (so `ugen` materializes `addiu $t3, $zero, -1`) and advances `ugen`'s temp register ring past `$t4` and `$t5` (which fold back to `$t3`), placing `0xFF0FFF`, `gRenderStateAllow = -1`, and `gLastChanAuxByte = 0xFF` in `$t6`, `$t7`, and `$t8`.

Measured with `fast_judge.py` and verified via `compile_and_diff` (`setup.py try`):
- Saved best (`best.c`): **340** (rechecked; historical 200)
- Standard `Gfx` `gRawWords(gDisplayListPtr++, ...)` macros + three separate `-1` stores (`cand3.c`): **55** (11 register rows)
- Daisy-chained read-back (`gMaterialStateCache[9] = -1; gMaterialStateCache[10] = gMaterialStateCache[9]; gMaterialStateCache[11] = gMaterialStateCache[10];`): **0** (byte-identical, 82/82 instructions)

## Failed experiments

All tested from the score-55 `cand3.c` baseline with `fast_judge.py`:
- Rooted read-back (`[10] = [9]; [11] = [9];`): **60**
- Chained assignment `[11] = [10] = [9] = -1;`: **60** (put `-1` in `$t3` and `0xFF0FFF` in `$t4`, did not skip `$t4/$t5`, and moved `&gMaterialStateCache` from `$v1` to `$a0`)
- Chained assignment `[9] = [10] = [11] = -1;`: **70**
- 2-way chains (`[9] = [10] = -1; [11] = -1;` and `[9] = -1; [10] = [11] = -1;`): **65**
- `extern u32 gMaterialStateCache[12];` (same type as `gRenderStateAllow`): **160** (CSE'd all four `-1` stores)
- Block-scoped `s32 tmp = -1;` / `register s32 tmp = -1;`, same-line stores, `*p++ = -1`, comma expression, `struct` fields, `void *` array: **55** (identical output to `cand3.c`)
- `for (i = 0; i < 3; i++) gMaterialStateCache[9 + i] = -1;`: **1207** (not unrolled)
- `ido-5.3 -O2` and `ido-7.1 -O3` on `cand3.c`: **55**
- `prove_chain.py --families all` on `cand3.c` (201 children): **55** (no improving child)

## Automation and scope

- Implemented as Rust-only `decomp-repair` family `constant_store_reread_daisy` (emits daisy-chained `dst[k] = dst[k-1]` and rooted `dst[k] = dst[0]` read-back variants for runs of 2+ adjacent same-constant stores).
- One-function controlled measurement on `func_802206A0` under `ido-7.1 -O2`.
