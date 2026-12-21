---
title: IDO 5.3 -O2 $at/$t0 block-copy idiom, base staging, and redundant u8 mask drop
kind: function
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-21
---

## Function shape and compiler

- **Target**: 41-instruction N64 function (`aero-fighters-assaul` `func_802F8ABC`), frame `0x40`, `$ra` at `0x14($sp)`.
- **Original project profile**: `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712` (saved best score `612`).
- **Actual compiler**: `ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul`.
- **Compiler signal**: The 7-word (`0x1C`-byte) struct/array block copy into `0x18($sp)` alternates `lw $at` / `sw $at` and `lw $t0` / `sw $t0`. `ido-5.3` (and `ido-5.3-cxx`) uses `$at` as one of the two block-copy temporaries, whereas `ido-7.1`, `ido-6.0-tables4`, and `ido-7.1-ncc` never use `$at` for block copies (they use `$t8`/`$t9` or `$t7`/`$t8`).

## Source changes and measured results (`fast_judge.py` and app `compiler_experiments` + `suggest`)

Starting from the saved best (`612` under `ido-7.1`, `592` under `ido-5.3` with `sp18[10]` and frame `0x48`):

1. **Switch compiler profile to `ido-5.3 -O2` and shrink local buffer to match the 7-word copy** (`sp18[10]` -> `sp18[8]` with `s16 *p` gave `590` and exact `0x40` frame; with `s16 val` and `s32 base` added, `sp18[7]` gives exact `0x40` frame at `0x18($sp)`).
2. **Stage global base in a local (`base = G;`) before each call and before the block copy**:
   - Without `base = G;`, IDO coalesced the global load directly into `$a0` and scheduled the second global load after the block copy (`590`).
   - With `base = G;` before the first call and before the 7-word block copy (`437` with `sp18[8]`; `390` with `sp18[7]` + `val` local), IDO kept `G` in `$v1` for both calls (`lui $v1; lw $v1; addiu $a0, $v1, 0x6b8`) and interleaved the second load into the block copy in the exact target order.
3. **Stage the dereferenced `s16` load (`val = **(s16 **)((s8 *)arg0 + 0x4C);`) and drop the redundant `& 0xFF` on the `u8` call parameter**:
   - Keeping `val & 0xFF` when the callee prototype already takes `u8` emitted an extra `andi $t7, $a1, 0xff; move $a1, $t7` (`390`) and shifted every subsequent `$t` temporary up by one (`$t8, $t1, $t2, $t3, $t4` instead of `$t7, $t0, $t1, $t2, $t3`).
   - Passing `val` directly to the `u8` parameter folded `andi $a1, $v0, 0xff` into the `jal` delay slot, restored `$t6, $t7, $t0..$t3`, and matched byte-identically: **`612` -> `0`** (verified via `compiler_experiments` trial `d65d31d0adf9058656a6` and applied via `suggest`).

## Failed experiments

- **Local float array initializer (`f32 vols[7] = { ... };`)**: In standalone ROM mode, the local `.rodata` initializer did not bind to the existing `.rodata` symbol, causing a data mismatch (`1537` under `ido-7.1`, `1517` under `ido-5.3`). Keeping the `extern` 7-word struct copy (`*(Blk7 *)sp18 = *(Blk7 *)D_...;`) avoided the `.rodata` reloc mismatch.
- **`ido-5.3 -O1`** (`2357`/`2402`): spills `$a0` to stack and fails to fold `andi` into the delay slot.
- **`ido-5.3 -O2 -mips1`** and **`-O2 -g3`**: `-mips1` inserts load-delay `nop`s in the block copy; `-g3` adds `move $a2, $a0` (`690`).
- **Passing `sp18[idx]` inline without `f32 f` local**: `ido-5.3` loads the float into an integer register (`lw $a1`) instead of `lwc1 $f0; mfc1 $a1, $f0`.

## Scope of evidence

- **Confirmed across toolchains**: `$at` in unrolled 7-word block copies distinguishes `ido-5.3`/`ido-5.3-cxx` from `ido-6.0-tables4`/`ido-7.1`/`ido-7.1-ncc`.
- **Single-function evidence**: The combined `base = G` pre-block-copy staging, `sp18[7]` sizing, and dropping redundant `& 0xFF` on a `u8` parameter were measured on this one function (`612` -> `0`).
