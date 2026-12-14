---
title: IDO 5.3 vs 7.1 redundant 0xFF mask on a u8 parameter (joint profile + source trap)
kind: finding
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-14
---

## Symptom

A 20-instruction N64 leaf getter in a project defaulting to `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712` stalled at score 40 (8 register-only diffs) across 73 attempts.

The target masks `u8 arg0` into `$t6`, computes `arg0 * 0xB4` into `$t8`, loads the base pointer into `$t7` mid-chain, homes `$a0` at `0($sp)`, and loads a byte field from `$t9`:

```asm
andi  $t6, $a0, 0xff
sll   $t8, $t6, 2
subu  $t8, $t8, $t6
...
lui   $t7, %hi(gPool)
lw    $t7, %lo(gPool)($t7)
...
sw    $a0, ($sp)
addu  $t9, $t7, $t8
lbu   $t0, 0xac($t9)
```

The m2c saved best already declared `u8 arg0`, but kept a redundant explicit mask `(arg0 & 0xFF)` inside the index expression:

```c
s32 fn(u8 arg0) {
    if (M2C_FIELD(((*(s32 *)&gPool) + ((arg0 & 0xFF) * 0xB4)), u8 *, 0xAC) == 0) {
        return 0;
    }
    return 1;
}
```

This creates a two-axis local-minimum trap:
- Under `ido-7.1`, `(arg0 & 0xFF)` swaps `$t6`/`$t7` (score **40**), while dropping the redundant mask to `arg0` or `((u8)arg0)` regresses to **125** (`ido-7.1-ncc` gives the same 40 / 125).
- Under `ido-5.3`, keeping `(arg0 & 0xFF)` shifts every temporary up by one (`$t8`/`$t9`/`$t0`/`$t1`), scoring **55** (worse than `ido-7.1`'s 40), so compiler probing on the saved best rejects `ido-5.3`.
- Combining both changes — switching to `ido-5.3` **and** dropping the redundant `& 0xFF` mask (`arg0`, `((u8)arg0)`, or typed struct indexing `gPool[arg0].field`) — scores **0** (byte-identical).

## Source change and measured result

| Source | `ido-7.1 -O2 ...` | `ido-5.3 -O2 ...` | `ido-7.1-ncc -O2 ...` |
| :-- | --: | --: | --: |
| Saved best (`u8 arg0`, `(arg0 & 0xFF) * 0xB4`) | 40 | 55 | 40 |
| Drop mask (`arg0 * 0xB4` or `((u8)arg0) * 0xB4`) | 125 | **0** | 125 |
| Typed pointer index (`gPool[arg0].field == 0`) | 125 | **0** | 125 |

- `decomprepair`'s existing `mask_to_narrow_cast` (`narrow_cast_index`) already emits `((u8)arg0)` from the saved best, so no new repair family is needed; the gap is that the permuter judges `mask_to_narrow_cast` only under the function's current profile (`ido-7.1`, where it regresses 40 -> 125) and compiler probing tests `ido-5.3` only on the unmodified saved best (where it regresses 40 -> 55).
- Verified with `fast_judge.py` and confirmed matched at score 0 in the app via `compiler_experiments` + `suggest`.

## Failed experiments that would otherwise be repeated

Under `ido-7.1`, none of the following moved past score 40:
- Declaring `s32 idx = arg0 & 0xFF;` or `u32 idx = arg0 & 0xFF;` (40).
- Declaring `s32 base = *(s32 *)&gPool;` before `idx` (255).
- Taking `u8 *p = &arg0;` or `s32 arg0` with `u8 *p = (u8 *)&arg0 + 3` (45 / 410).
- Running `mask_to_narrow_cast`, `return_constant_swap`, `scalar_global_array_view`, or `unsigned_mask_modulo` under `ido-7.1` (all >= 40).

## Evidence scope

- Controlled 3-toolchain x 3-source comparison on one 20-instruction N64 leaf getter (`fast_judge.py`), corroborated by adjacent matched getters in the same TU whose prologues match the identical 12-instruction `andi $t6` / `lui $t7` / `sw $a0, ($sp)` / `addu $t9, $t7, $t8` sequence and whose nearest deciding neighbours were compiled with `ido-5.3 -O2`.
- Takeaway: when an `ido-7.1` near-match on a `u8` parameter keeps an m2c `(arg0 & 0xFF)` mask and stalls on `$t6`/`$t7` register swaps while nearby functions use `ido-5.3`, test `ido-5.3` **after** dropping the redundant `& 0xFF` mask (or applying `mask_to_narrow_cast`) rather than probing `ido-5.3` on the masked best alone.
