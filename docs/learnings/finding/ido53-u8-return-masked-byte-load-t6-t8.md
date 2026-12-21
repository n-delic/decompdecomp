---
title: "IDO 5.3 vs 7.1 u8 return of masked byte global emits lui $v0; lbu $t6/$t8; jr $ra; andi $v0, $t6/$t8, K"
kind: finding
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-21
---

### Symptom and compiler/flags

A 15-instruction N64 leaf (`getCraftSideFlagBit` at `0x8030A814` in `aero-fighters-assaul`, assigned to `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`) stayed at score **20** across 171 attempts with only 4 register-allocation rows differing:

```asm
# Target (two branches: arg0 == 0xA -> & 0x10, arg0 == 0xB -> & 0x20):
lui   $v0, %hi(D_80348BAC)
lbu   $t6, %lo(D_80348BAC)($v0)
jr    $ra
andi  $v0, $t6, 0x10
...
lui   $v0, %hi(D_80348BAC)
lbu   $t8, %lo(D_80348BAC)($v0)
jr    $ra
andi  $v0, $t8, 0x20
```

The defining fingerprint is:
1. `lui $v0, %hi(sym)` paired with `lbu $t6, %lo(sym)($v0)` and `jr $ra; andi $v0, $t6, K` (address in `$v0`, loaded byte in `$t6`).
2. The second branch skips `$t7` and lands in `$t8` (`lbu $t8, %lo(sym)($v0); jr $ra; andi $v0, $t8, K2`).

### Source change and measured results

Neither changing the compiler alone nor changing the return type alone improved the score — both made it far worse — which kept earlier agents trapped at score 20 under `ido-7.1`:

| Source | Compiler (`-O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul`) | Score | Diff summary |
| :-- | :-- | --: | :-- |
| `s32 getCraftSideFlagBit(s32 arg0)` | `ido-7.1`, `ido-6.0`, `ido-7.1-ncc`, `mipspro-7.4.4` | **20** | Exact 15 insns, but `lbu $v0, %lo($v0); jr $ra; andi $v0, $v0, K` in both branches |
| `u8 getCraftSideFlagBit(s32 arg0)` | `ido-7.1` | **510** | Emits extra `andi $v0, $v0, 0xff` in both branches |
| `s32 getCraftSideFlagBit(s32 arg0)` | `ido-5.3`, `ido-5.2`, `ido-5.3-cxx` | **485** | Emits `lbu $v0; andi $t6/$t7, $v0, K; jr $ra; move $v0, $t6/$t7` (17 insns) |
| `u8 getCraftSideFlagBit(s32 arg0)` | `ido-5.3` | **0** | Byte-identical (`u16` return and `(u8)(D & K)` cast under `ido-5.3` also score **0**) |

Exact matching source (applied per-function via `suggest` under `ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul`, matching caller `loadCraftSideLevels`'s `u8 getCraftSideFlagBit(s32);` declaration):

```c
extern u8 D_80348BAC;

u8 getCraftSideFlagBit(s32 arg0) {
    if (arg0 == 0xA) {
        return D_80348BAC & 0x10;
    }
    if (arg0 == 0xB) {
        return D_80348BAC & 0x20;
    }
    return 0;
}
```

Hypothesis (not confirmed in IDO source): under `ido-5.3 -O2`, returning a narrow unsigned type (`u8` or `u16`) inserts a narrow conversion around `D & K` that shifts the `lbu` result into `ugen`'s round-robin temp (`$t6`) while keeping `lui` in `$v0`, folds the redundant `& 0xFF` with `& K` into `andi $v0, $t6, K` in the `jr $ra` delay slot (eliminating `ido-5.3`'s `move $v0, $t6`), and consumes `$t7` from the temp ring so the next branch allocates `$t8`.

### Failed experiments

- Under `ido-7.1 -O2/-O3/-g3/-mips1/-Wa,-O0..-O2/-Wu,-O0..-O2/-Wo,-O0..-O1`, `ido-6.0`, `ido-7.1-ncc`, and `mipspro-7.4.4`: ~100 C/C++ variants (all return/param widths, pointer/struct/array/union/bitfield declarations, casts, masks, ternaries, gotos, switches, `-O3` static helpers, C++ inline methods/refs) all stayed at **20** (`lbu $v0`), **30** (`lbu $v1`), or worse.
- Under `ido-5.3 -O2`: `u32` return (**485**), `s8` return (**810**), `u8` local per branch (**495**), `s32` result local (**230**), `switch` (**680**).

### Permuter coverage

No `decomp-repair` C family was added because the match requires switching the function's compiler from `ido-7.1` to `ido-5.3` jointly with narrowing the return type from `s32` to `u8` (under `ido-7.1`, `s32 -> u8` regresses 20 -> 510).

### Scope of evidence

Controlled comparison across `ido-7.1`, `ido-7.1-ncc`, `ido-6.0`, `ido-5.3`, `ido-5.2`, `ido-5.3-cxx`, and `mipspro-7.4.4` on `getCraftSideFlagBit` (15 instructions), verified exact (score **0**) in `fast_judge.py` and recorded matched in the running app via `suggest`.
