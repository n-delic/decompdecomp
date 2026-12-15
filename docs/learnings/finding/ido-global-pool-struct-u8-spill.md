---
title: IDO 7.1 typed struct pool pointer preserves u8 parameter spill and 0x20 frame
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: controlled
date: 2026-12-15
---

## Symptom & Compiler

In `aero-fighters-assaul` (`func_80201880`, 40 instructions, IDO 7.1 `-O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`), a getter taking a `u8` index parameter checks `arg0 < gNumEmitters` (asserting via `fault_assert` on failure), returns `0.0f` if out of range, and otherwise returns a float field at offset `0x70` in a `0xB4`-byte record from a dynamically allocated global pool (`gEmitterPool`).

The target has a `0x20`-byte frame (`$ra` at `0x14($sp)`, `$v1` spill at `0x1C($sp)`, `$a0` home at `0x20($sp)`) and spills **both** the `int`-promoted index (`sw $v1, 0x1C($sp)` / `lw $v1, 0x1C($sp)`) **and** the `u8` parameter (`sb $a3, 0x23($sp)` / `lbu $a3, 0x23($sp)`) across `fault_assert`.

## Source Change & Measured Result

Replacing raw byte-offset arithmetic on `extern s32 gEmitterPool[];`:
```c
return *(f32 *)((u8 *)(gEmitterPool[0] + var_a3 * 0xB4) + 0x70);
```
with a typed `0xB4`-byte struct pointer `extern Emitter *gEmitterPool;` and direct indexing `return gEmitterPool[arg0].vol;` (removing the `volatile s32 scratch;`, `u8 var_a3;`, `s32 temp_v1;`, and `do { var_a3 = arg0; } while (0);` scaffolding) dropped the exact judge score from:
- saved best `129` → `0` (byte-identical)
- plain form `175` → `0`

Automated in `decomp-repair` as Rust-only family `global_pool_ptr_struct` (RetroReversing/decomp-repair#3368):
- child 0 (pure struct pointer retype on `best.c`): `129` → `5`
- child 1 (combined struct pointer retype + narrow parameter-copy scaffold strip on `best.c`): `129` → `0`

## Failed Experiments

- Raw byte-offset arithmetic with plain `u8 arg0` (no `var_a3` local): `625` on `ido-7.1 -O2` (`365` on `ido-5.3 -O2`). IDO CSE'd the `int`-promoted `arg0` across the whole function and dropped the `sb`/`lbu $a3, 0x23($sp)` spill.
- Taking `&arg0` (`*(u8 *)((char *)&arg0)` or `(u8 *)&arg0 + 3`, as in the matched setter neighbours `func_8020178C`/`func_80201920`): `2285` on `ido-7.1 -O2` (replaces `andi $a3, $a0, 0xFF` with `lbu $v1, 0x23($sp)`).
- Keeping `u8 var_a3 = arg0;` with typed `Emitter *gEmitterPool`: `2` (frame stays `0x20` and dual spills appear, but one copy/register stays off until `var_a3` is inlined to `arg0`).

## Scope

Controlled comparison on one function (`func_80201880`); the same raw pool-indexing blocker appears on its twins `func_8020164C` and `func_802016EC`. Hypothesis (not checked in IDO source): IDO's uopt keeps the narrow `u8` parameter live separately from its `int` promotion when used as a typed struct-array subscript `gPool[arg0].field`, whereas explicit byte arithmetic `gPool[0] + arg0 * 0xB4` promotes `arg0` to `int` at every use and lets uopt coalesce both into one 32-bit spill.
