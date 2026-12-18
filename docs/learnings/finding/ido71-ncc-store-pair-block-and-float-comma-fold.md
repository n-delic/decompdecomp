---
title: IDO 7.1 NCC compound-block store-pair swap and zero-local float-constant comma fold
kind: finding
compiler: ido-7.1-ncc -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-18
families: [ido_store_pair_compound_block, ido_float_const_local_comma_fold]
---

## Case

`func_8031F81C` in `aero-fighters-assaul` (105 instructions, N64 C++ constructor, originally tracked under the project default `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`).

The saved best (score **152**) had three remaining issues:
1. Initial `s16` field stores were out of order (`0x98..0xD6` swapped `$a2`/`$a3` and 7 `sh` stores), and the first virtual call (`0x54($v1)`) carried two hallucinated trailing integer arguments (`0x14, 0x20`) that shifted `$t1..$t7` across the function.
2. Two consecutive single-use `s16` stores (`0x9C = 0x18D` and `0xA6 = 1`) emitted `addiu $t8, 0x18d; addiu $t9, 1; ... sh $t8, 0x9c($s0); sh $t9, 0xa6($s0)` where the target (and siblings `func_8031FA08`, `func_8031FF28`) emitted `sh $t9, 0xa6($s0)` before `sh $t8, 0x9c($s0)` with the same `addiu` order.
3. The saved best declared 7 scalar locals (`__repair_narrow_0`, `k = 255.0f`, `one = 1.0f`, `s16b`, `s16c`, `s16d`, `v1`), inflating the stack frame to `0x40` vs target `0x28` (where only 1 four-byte local fits above the `0x20($sp)` CSE spill of `arg0 + 0xEC`). Folding `k`/`one` directly to `255.0f`/`1.0f` caused IDO to constant-fold `0.125f * 255.0f` and `1.0f * 255.0f`.

## Source change and measured result

Measured with `fast_judge.py` and verified byte-identical (`score 0`) in the running app via `suggest`:

1. Reorder initial `s16` stores (`0xB4, 0xD6, 0x9C, 0xA6, 0x98, 0x9A, 0xA0, 0xA4`): **152 -> 82**.
2. Drop hallucinated 3rd/4th args on the `0x54($v1)` virtual call (leaving `(this, 7.0f)`): **82 -> 22** (0 regalloc diffs; only frame `0x40` vs `0x28` and the `0x9C`/`0xA6` store swap remained).
3. Wrap the adjacent `0x9C` / `0xA6` stores in a plain compound block `{ *(s16 *)(arg0 + 0x9C) = 0x18D; *(s16 *)(arg0 + 0xA6) = 1; }`:
   - Hypothesis (unconfirmed in proprietary IDO source): wrapping two consecutive single-use constant `s16` stores in a plain `{ ... }` block preserves their `addiu` register allocation order (`$t8`, `$t9`) while flipping their `sh` store emission order (`sh $t9, 0xa6($s0); sh $t8, 0x9c($s0)`) with zero stack frame cost.
   - Under `ido-7.1`: **22 -> 2** (only frame `0x40` vs `0x28`).
4. Drop `__repair_narrow_0`, `v1`, `s16b`, `s16c` (replacing `D_80347908` with its ROM literal `0.8f`), fold `k = 255.0f` -> `(0, 255.0f)` and `one = 1.0f` -> `(f32)1.0` (leaving only `s32 s16d;` as the single local), use `(void *)((s32)*(s16 *)(...) + (s32)arg0)` for virtual-call `this` adjustment, and switch compiler to `ido-7.1-ncc` (same flags):
   - Hypothesis (unconfirmed in proprietary IDO source): `(0, 255.0f)` prevents `cfe`/`edgcpfe` from constant-folding `0.125f * (0, 255.0f)` without reserving a `f32 k` local slot; under `ido-7.1` C (`cfe`), `0.125f * (0, 255.0f)` commutes the `mul.s` operands and keeps a `0x30` frame (score **32**), whereas under `ido-7.1-ncc` (`edgcpfe`), source `mul.s` operand order is preserved and the frame shrinks to `0x28` with `0x20($sp)` spill: **score 0** (byte-identical, 105/105 instructions).

## Failed experiments

- Under `ido-7.1`: keeping only `f32 k = 255.0f;` with `0.8f`/`0.2f` literals and `{ 0x9C; 0xA6; }` reached frame `0x28` / spill `0x20($sp)` (0 stack diffs) at score **40**, but swapped `$v0`/`$t0` between `0.2f * k` and `(f32)1.0 * k`.
- Under `ido-7.1`: `union { f32 k; s32 d; }` kept score 40 when only `u.k` was accessed, but accessing both `u.k` and `u.d` spilled the union to `0x24($sp)` (score 9285).
- Under `ido-7.1`: `ido-5.3 -O2` gave identical scores to `ido-7.1` (`22` on `c22.c`, `60` on `c60.c`); `-O3` scored 1070; `-mips1` scored 7220.

## Scope of evidence

One function (`func_8031F81C`, `aero-fighters-assaul`) with controlled single-step measurements on `fast_judge.py` and live verification via `suggest`; the same `0xA6`/`0x9C` store-order pattern and `0x28` frame appear in open siblings `func_8031FA08` and `func_8031FF28`.
