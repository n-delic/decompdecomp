---
title: IDO 7.1 void callee prototype + comma-wrapped nested pointer deref allocates $v0
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: observation
date: 2026-12-11
families: [ido_void_call_comma_deref_base]
---

## Case, compiler, and flags

- Project: `aero-fighters-assaul`, function `func_80301374` (86 instructions, N64).
- Compiler: `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`.
- Saved best (score 10, 2 regalloc rows) had a standalone call followed by an inline nested pointer-dereference store:
  ```c
  s32 func_8030888C(void *, s32, s32, s32, s32, s32, f32, s32);
  ...
  func_8030888C(arg0, 0, 0, 0, 0xFF, 0, -7.0f, 0);
  *((f32 *) (((char *) (*((void **) (((char *) arg0) + 0x14)))) + 0x7160)) = 8.0f;
  ```
- Residual diff: target used `lw $v0, 0x14($s0)` / `swc1 $f8, 0x7160($v0)`, while candidate used `$t3`.

## Source change and measured before/after

Hypothesis (IDO 7.1 has no public compiler source):
- An inline nested dereference after a call uses IDO's round-robin `$tN` temp pool (`$t3`).
- Wrapping the inner dereference in a comma expression `(0, *((void **) (((char *) arg0) + 0x14)))` moves the temp into the `$v0/$v1` pool, but when the preceding callee is declared `s32`, IDO treats `$v0` as defined/clobbered by the call and allocates `$v1` instead (still score 10).
- Changing the unused-result callee prototype (`func_8030888C`, or all unused-result callees) from `s32` to `void` **together with** `(0, ...)` — or wrapping the comma-deref store in `do { ... } while (0);` — lets IDO allocate `$v0` directly.

Measured with `fast_judge.py` and confirmed via `setup.py try` (`compile_and_diff`):
- Baseline (`best.c`): score 10 (`$t3` vs `$v0`).
- `(0, inner_deref)` alone (`cand1.c`): score 10 (`$v1` vs `$v0`).
- `void` prototypes + `(0, inner_deref)` (`cand11.c`, submitted): **score 0 (byte-identical)**, rev `2c368b415c140f61ee21`.
- `do { ... (0, inner_deref) ... } while (0);` fallback (`cand5.c`): **score 0 (byte-identical)**.
- Automated in Rust-only `decomp-repair` family `ido_void_call_comma_deref_base` (PR #2892): all 3 emitted children on `best.c` scored **0** under `fast_judge.py`.

## Failed experiments

- Splitting the store into a separate local assignment `temp = *(void **)((char *)arg0 + 0x14); *(f32 *)((char *)temp + 0x7160) = 8.0f;` (with or without a second local `temp2`): score 205–225 (schedules `lw` before `mtc1 $at, $f8` and shifts `$v0` to `$v1`).
- Inline assignment `*(f32 *)((char *)(temp = ...) + 0x7160) = 8.0f;`: score 10 (`$v1` vs `$v0`).
- `do { temp = ...; } while (0);` before the store: score 60 (reorders `lw $v0` before `mtc1 $at, $f8`).
- Plain `do { *(f32 *)((char *)*(void **)... + 0x7160) = 8.0f; } while (0);` without `(0, ...)`: score 10 (still `$t3`).
- Typed struct rewrite (`arg0->unk14->unk7160 = 8.0f;`) without `temp`: score 45 (all 3 reloads use `$t1/$t3/$t5` instead of `$v0`).

## Scope of evidence

- Single-function controlled before/after measurement on `func_80301374` (`aero-fighters-assaul`), corroborated by matched neighbour `func_803227C8` which also uses `(0, *((void **) (((s8 *) arg0) + 0x14)))` on the same `0x7160` store.
