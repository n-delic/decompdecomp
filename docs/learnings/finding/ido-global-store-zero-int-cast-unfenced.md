---
title: IDO 7.1 unfenced zero-offset (s32) global-store cast fixes $a0/$a1 -> $a1/$a2 and lui scheduling
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-14
families: [global_store_zero_int_cast_unfenced]
---

## Function and compiler

`func_802CC2F4` in `aero-fighters-assaul` (79 instructions, `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`).
A guarded initialization block zeroes fields of three global array/struct symbols (`D_80348B50`, `D_80348B70`, `D_80348B58`) and then calls `func_8030AA50(&D_8032AA94)`.

The saved best (score **50**) had exact instruction order and opcodes but 10 register-allocation differences: `D_80348B70` and `D_80348B58` were allocated `$a0`/`$a1` instead of `$a1`/`$a2`. It relied on a `do { ... } while (0);` fence around the tail stores + calls and a `(0 + (s32) D_80348B70)` cast on the first `D_80348B70` store.

## Source change and measured results

Measured with the app's exact judge (`fast_judge.py` and `compile_and_diff` via `setup.py try`, `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`):

- Saved best (`do { ... } while (0);` fence + `*(s16 *)(0 + (s32) D_80348B70) = 0;` + `*(s32 *)(D_80348B58 + 0) = 0;`): **50** (10 regalloc rows: `$a0`/`$a1` vs `$a1`/`$a2`).
- Strip `do { ... } while (0);` alone (`plain.c`): **180** (0 regalloc rows — `$v1`, `$a1`, `$a2`, `$a0` all match; only `lui/addiu $a2, D_80348B58` and `lui $a0, D_8032AA94` are reordered by 3 instructions).
- Rewrite `*(s32 *)(D_80348B58 + 0) = 0;` to `*(s32 *)(0 + (s32) D_80348B58) = 0;` alone (keeping the fence): **245**.
- Strip `do { ... } while (0);` **and** rewrite `*(s32 *)(D_80348B58 + 0) = 0;` to `*(s32 *)(0 + (s32) D_80348B58) = 0;`: **0** (byte-identical match, 79 instructions).
- From the fully plain baseline without either `0 + (s32)` cast (`no0p`): **330** -> `0 + (s32) D_80348B70` only **180** -> `0 + (s32) D_80348B58` only **120** -> both casts **0**.

Hypothesis (not confirmed in IDO source, which is proprietary): under IDO 7.1 `-O2`, removing the `do { ... } while (0);` fence keeps `func_8030AA50(&D_8032AA94)` in the same allocation scope so `$a0` is reserved for `&D_8032AA94`, shifting `D_80348B70`/`D_80348B58` into `$a1`/`$a2`. Meanwhile, casting the zero-offset base `SYM + 0` to `0 + (s32) SYM` turns the first store of each global-array run into an integer-derived pointer dereference (an alias barrier), preventing IDO from reordering `lui/addiu` materialization across adjacent global-array store runs.

Implemented as the Rust-only `decomp-repair` family `global_store_zero_int_cast_unfenced`.

## Failed experiments

- Unrolling `for (i = 0; i < 3; i++)` for `D_80348B70`/`D_80348B58`: 3969 / 1825 (IDO `-O2` does not unroll).
- Merging `D_80348B50`/`D_80348B58`/`D_80348B70` into one struct: 1450 (folds `+0x8`/`+0x20` into `$v1` offsets instead of separate `lui`/`addiu`).
- Three separate structs without `0 + (s32)`: 330 (same scheduling issue as `no0p`).
- Local pointer variables (`s16 *p70`, `s32 *p58`, `void *p94`) and chained zero assignments (`a = b = 0`): 50–1595 (no improvement).
- Moving `do { ... } while (0);` boundaries across lines 20–44: best remained 50.
- Alternative compilers (`ido-5.3 -O2`: 50/180; `ido-7.1 -O2 -g3`: 755).

## Scope of evidence

One function (`aero-fighters-assaul` `func_802CC2F4`, 79 instructions) with controlled ablations of the fence removal and each `0 + (s32)` cast under the app's exact judge.
