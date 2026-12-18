---
title: IDO 5.3 u8 loop increment fingerprint and non-zero struct-offset CSE suppression
kind: finding
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: controlled
date: 2026-12-18
---

## Symptom & Compiler

In `aero-fighters-assaul` (`func_80201388`, 48 instructions, project default `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`), a pool allocator iterates `u8 i` from `0` to `gNumEmitters`, checks `gEmitterPool[i].unkAC == 0`, logs `"Returning emitter %d\n"` and returns `i`, or calls `func_80231C58(i, "AUD_NEMITTERS", &gNumEmitters)` and returns `0xFF`.

Three distinct mismatches blocked 93 prior attempts at score `189`:
1. **Raw byte-offset pool indexing + stray spilled-offset argument**: `best.c` declared `extern s32 gEmitterPool;` with `*(u8 *)((u8 *)gEmitterPool + (i * 0xB4 + 0xAC))`, an unused `s32 pad;`, a `do { ... } while (0);` wrapper, and a stray 3rd argument `i * 0xB4` on `func_802011D0` (m2c saw `$a2` live across the call because `mflo $a2` was spilled to `0x18($sp)`). This bloated the frame from `0x28` to `0x30` and shifted `i` into `$a3`.
2. **IDO CSE of `&gNumEmitters` into `$a3`**: Once `gEmitterPool` was retyped to `Emitter *gEmitterPool` (fixing the frame to `0x28` and matching all 40+ body instructions), reading `gNumEmitters` before the loop and passing `&gNumEmitters` after the loop caused both IDO 7.1 and IDO 5.3 to CSE `&gNumEmitters` into `$a3` (`lui $a3; addiu $a3; lhu $v0, ($a3)` and `move $a2, $a3`), whereas the target emits separate `lui $v0; lhu $v0, %lo(gNumEmitters)($v0)` and `lui $a2; addiu $a2, %lo(gNumEmitters)`.
3. **IDO 5.3 vs IDO 7.1 `u8` loop increment**: At the loop back-edge, the target emits:
   ```asm
   andi $t1, $v1, 0xff
   slt  $at, $t1, $v0
   bnez $at, .L802013B8
   move $v1, $t1
   ```
   Under `ido-7.1`, the clean `for (i = 0; i < gPoolConfig.numEmitters; i++)` compiles every other instruction identically (`score 210`), but emits `andi $v1, $v1, 0xff; slt $at, $v1, $v0; bnez $at, 0x30; nop`.

## Source Change & Measured Result

1. Retyped `gEmitterPool` to `Emitter *` (`0xB4`-byte struct), dropped `s32 pad;`, the `do { ... } while (0);` fence, and the stray `i * 0xB4` argument:
   - `ido-7.1`: `189` → `940` (frame fixed `0x30` → `0x28`, body exact; `&gNumEmitters` CSEd into `$a3`)
   - `ido-5.3`: `189` → `570` (frame `0x28`, body + `andi $t1; move $v1, $t1` exact; only `&gNumEmitters` CSE left)
2. Replaced standalone `extern u16 gNumEmitters;` with the real parent struct field `gPoolConfig.numEmitters` at offset `0x3A` (matching neighbour `func_802011EC`, where `gPoolConfig` is at `0x80280BC0` and `gNumEmitters` is at `0x80280BFA`):
   - `ido-7.1`: `940` → `210` (only the 3-row `u8` loop increment differs)
   - `ido-5.3`: `570` → `0` (byte-identical)
3. Applied per-function compiler profile `ido-5.3` (same flags `-O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`) via `compiler_experiments` + `suggest`: verified `matched` score `0`.

Extended `decomp-repair` Rust-only family `global_pool_ptr_struct` to match parenthesized `(idx * STRIDE + OFF)` pool accesses and emit a combined child that strips unused `pad` locals, `do { if (...) } while (0);` wrappers, and stray trailing `idx * STRIDE` call arguments.

## Failed Experiments

- `extern u16 gNumEmitters[];` and a 0-offset wrapper struct `struct { u16 numEmitters; } gNumEmitters;`: still CSEd `&gNumEmitters` into `$a3` (`940` on `ido-7.1`, `570` on `ido-5.3`). Only accessing `numEmitters` at non-zero offset `0x3A` of `gPoolConfig` suppressed the CSE.
- `volatile u16 gNumEmitters`: `1307` on `ido-7.1` (reloaded inside loop).
- `u8 *gEmitterPool` with raw `i * 0xB4 + 0xAC`: `350` on both `ido-7.1` and `ido-5.3` (avoided `&gNumEmitters` CSE only by keeping an extra `int` copy of `i` in `$a1` and using `$a3` for `0xB4`).
- `while`, `if + do-while`, `for` with `break`, `register u8 i`, `u16 i`: all failed to remove the `andi $v1; nop` difference under `ido-7.1`.

## Scope

Controlled comparison on `func_80201388`. Hypothesis (not checked in IDO source): IDO's uopt CSEs `LDA(sym)` between a direct load and an address-of expression for a 0-offset global, but not when the load/address is lowered through a non-zero struct member offset (`gPoolConfig + 0x3A`). IDO 5.3's `uopt`/`ugen` retains the `andi tmp, reg, 0xff` / `move reg, tmp` delay-slot copy on `u8` loop increments where IDO 7.1 coalesces it in place and leaves `nop`.
