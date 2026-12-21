---
title: IDO 7.1 bare-block GBI cursor expansion vs do-while wrapper
kind: function
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-21
---

## Function and symptom

127-instruction N64 display-list builder (`func_8022261C`, `aero-fighters-assaul`) emitting 16 consecutive RDP commands (`gDPSetScissor`, `gDPPipeSync`, `gDPSetRenderMode`, `gDPSetCycleType`, `gDPSetFillColor`, `gDPSetColorImage`, `gDPFillRectangle`, etc.) with two `osVirtualToPhysical` calls.

The saved best (score **592**, 162 prior attempts) kept m2c's flat function-scoped `s32 *temp_v1_*` locals, byte-cast cursor advances (`gDisplayListPtr = (s8 *) p + 8;`), byte-offset stores (`(*(s32 *)((char *)(p) + 0/4))`), a `do { ... } while (0);` fence around commands 3–6, and bogus 3-argument calls `osVirtualToPhysical(addr, &gDisplayListPtr, 0xE7000000)`. That produced a `-0x30` stack frame instead of the target's `-0x50` frame (`$ra` at `0x14($sp)`, the two `gDPSetColorImage` cursor pointers spilled at `0x2C($sp)` and `0x1C($sp)`).

## Key finding and measured progression (`fast_judge.py` under `ido-7.1 -O2`)

1. Saved best (`best.c`): **592** (`-0x30` frame; 50 regalloc, 8 operand, 2 stack, 2 reordered, 1 extra, 1 missing).
2. Rewriting all 16 commands as `do { Gfx *_g = gDisplayListPtr++; _g->words.w0 = ...; _g->words.w1 = ...; } while (0);` with 1-argument `osVirtualToPhysical(addr)`: **1885**.
   - Even though the `do { ... } while (0)` form reproduced the exact `-0x50` frame, `0x14($sp)` `$ra`, and `0x2C($sp)`/`0x1C($sp)` spill offsets, `ido-7.1`'s `uopt` shifted `&gDisplayListPtr` and `_g` from `$a1`/`$v1` to `$v1`/`$v0` and changed instruction scheduling around command 3 (`0xB900031D`/`0x0F0A4000`) and the two `osVirtualToPhysical` reloads.
3. Dropping the `do { ... } while (0)` wrapper to standard libultra `gbi.h` **bare blocks** `{ Gfx *_g = (Gfx *)(gDisplayListPtr++); _g->words.w0 = ...; _g->words.w1 = ...; }`: **0** (byte-identical, 127/127 instructions; verified via `compile_and_diff`, rev `3d99b021f8cf6663eb84`).
   - All of these bare-block spellings matched **0**: `union Gfx` with cast, `union Gfx` without cast, `struct { u32 w0, w1; } Gfx`, separate `Gfx *_g = gDisplayListPtr; gDisplayListPtr++;`, and `s32 *gDisplayListPtr` with `{ s32 *_g = gDisplayListPtr; gDisplayListPtr += 2; _g[0] = ...; _g[1] = ...; }`.
   - Under bare blocks, IDO 7.1 automatically reproduced the `$a1`/`$v1`/`$a2` allocation, the `$ra` and `$t2` spill reloads at `0x2C($sp)` and `0x1C($sp)`, the hoisted `lui $a0` loads, and the `w1`-before-`w0` store scheduling on commands 3 and 14–16 without manually swapping `w1` before `w0` in C.

## Failed experiments

- `do { ... } while (0)` wrapper around each `Gfx *_g` block: **1885** under `ido-7.1 -O2`, `ido-7.1 -O3`, `ido-6.0-tables4 -O2`, `ido-5.3 -O2`, and `ido-5.3-cxx -O2`.
- `ido-7.1-ncc -O2` on the `do { ... } while (0)` form: **1649** (recovered `$a1`/`$v1`, but collapsed the frame to `-0x20`).
- `s32 func_8022261C(void)` return type on the `do { ... } while (0)` form: **1885** (no change).
- Single function-scoped `Gfx *_g;` reused across all 16 commands: **2052**.
- Manually swapping `w1` before `w0` in command 3 (`union_cmd3_w1`): **60**; swapping command 3 and commands 14–16 (`union_w1_3_tail`): **135**.

## Permuter gap (`RetroReversing/decomp-repair`)

`gbi_word_cursor_block` (and `gbi_block_cursor` / `gbi_macro_commands`) emitted **0 proposals** on both `best.c` and `plain.c` (and would also miss the raw m2c draft) for four concrete reasons in `src/modules/gbi_word_cursor_block.rs`:

1. **Byte-cast `+ 8` cursor advances**: `try_match_sequence` only accepts `G = p + 2;` / `G += 2;`, not `G = (s8 *) p + 8;`, `G = (s32 *) ((s8 *) p + 8);`, or `G = p + 8;` paired with byte-offset stores.
2. **Byte-offset deref stores**: `w0_re`/`w1_re` only accept `*p` / `p[0]` / `p[1]` / `*(p + 1)`, not `(*(s32 *)((char *)(p) + 0/4))` or `M2C_FIELD(p, s32 *, 0/4)`.
3. **`w1`-before-`w0` store order**: matching `w1` immediately `break`s out of the sequence loop even when `w0.is_none()`, rejecting commands where m2c emitted `w1` before `w0` (commands 3, 14, 15, 16).
4. **Trailing leftover register arguments after `&G`**: `strip_addr_arg` removes only `&G` from `osVirtualToPhysical(addr, &G, 0xE7000000)`, leaving the trailing `$a2` constant `0xE7000000` (and its prototype parameter) intact instead of trimming `pos..old_arity`. Also `decl_re` does not strip `register`-qualified dead locals (`register s32 *temp_v1_4;`).

## Scope

Single-function verified observation on `func_8022261C` (`aero-fighters-assaul`, IDO 7.1 `-O2`); the bare-block vs `do { ... } while (0)` distinction and the `gbi_word_cursor_block` gaps apply generally to N64 IDO display-list builders emitted by m2c.
