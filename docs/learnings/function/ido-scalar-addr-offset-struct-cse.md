---
title: IDO 7.1 CSE of a scalar global address avoided by non-zero-offset struct member
kind: function
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: observation
date: 2026-12-18
---

A 28-instruction N64 sprite-pool allocator (`func_80233CE8` in `aero-fighters-assaul`) that scans `gSpritePool` up to
`gPoolConfig.nsprts` (`gSprtCount` at `+0x2C`), sets `active = 1` on the first free slot and returns its index, or
calls `func_80231C58(i, sSprtNsprtsLabel, &gPoolConfig.nsprts)` and returns `-1`.

The target loads the count at entry via `lui $v0, %hi(gSprtCount); lhu $v0, %lo(gSprtCount)($v0)` and materialises
`&gSprtCount` (`lui $a2; addiu $a2`) separately at the call site. Declared as a standalone scalar
`extern u16 gSprtCount;`, IDO 7.1 `-O2` CSEs `&gSprtCount` to entry (`lui $a2; addiu $a2; lhu $v0, ($a2)`) and reuses
`$a2` at the call: score 315. Accessing the same address as a non-zero-offset struct field (`gPoolConfig.nsprts` at
`+0x2C`, or `extern struct { u8 pad[0x4]; u16 value; } D_80280BE8;` with `D_80280BE8.value` / `&D_80280BE8.value`)
prevents IDO from CSEing the address across the loop: 315 -> 0 (byte-identical).

Failed experiments (all remained 315 with identical codegen): offset-0 struct wrap (`extern struct { u16 value; }`),
union wrap, `u16 gSprtCount[1]`, pointer arithmetic `((_Wrap4 *)((u8 *)&gSprtCount - 4))->value`, and `(&gSprtCount - 1)[1]`
(IDO folds the constant offset back to `gSprtCount + 0`). Caching the count in a local `u16`/`s32` caused IDO to unroll
the loop (4485–4645).

Controlled and one-function evidence: one function (`func_80233CE8`).

Permuter family: added Rust-only `scalar_addr_offset_struct` in `RetroReversing/decomp-repair#3632`, verified `315 -> 0`
in one proposal from `best.c` with `D_80280BEC`.
