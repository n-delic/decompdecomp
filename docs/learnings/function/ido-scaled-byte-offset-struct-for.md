---
title: IDO strength-reduced byte-offset do-while loop to typed struct for loop with continue
kind: function
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: observation
date: 2026-12-17
---

## Function and compiler

64-instruction N64 sprite draw loop (`func_8023403C` in `aero-fighters-assaul`), compiled with `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`.

The saved best (score 140, 28 register-allocation differences) wrote the loop in IDO's strength-reduced byte-offset form:

```c
extern s32 gSpritePool;
extern u16 gSprtCount;

i = 0;
if (gSprtCount > 0) {
  do {
    p = (u8 *)(i + gSpritePool);
    if (p[0] == 0 || p[2] == 0) {
    } else if (*(u16 *)(p + 0xC) == 0xFFF) {
    } else {
      func_80233EA0(p);
    }
    i += 0x64;
  } while (i < (((((gSprtCount << 2) - gSprtCount) << 3) + gSprtCount) << 2));
}
```

## Source change and measured result

Retyping `gSpritePool` as a pointer to a `0x64`-byte struct (`typedef struct { ... } Sprite; extern Sprite *gSpritePool;`), retyping `p` to `Sprite *`, and rewriting the loop as a natural `for (i = 0; i < gSprtCount; i++)` loop with `p = &gSpritePool[i];` and `continue;` guards lets IDO perform its own strength reduction (`sll/subu/sll/addu/sll` for `gSprtCount * 0x64`) with the target's exact register allocation:

```c
for (i = 0; i < gSprtCount; i++) {
  p = &gSpritePool[i];
  if (p->unk0 == 0 || p->unk2 == 0) {
    continue;
  }
  if (p->unkC == 0xFFF) {
    continue;
  }
  func_80233EA0(p);
}
```

Measured with `fast_judge.py` and confirmed with `compile_and_diff` (`ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`): **140 → 0** (byte-identical, 0 scaffolding). Also tested byte-identical under `ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul`.

Automated in `decomp-repair` as the Rust-only family `scaled_byte_offset_struct_for` (PR `RetroReversing/decomp-repair#3592`), verified to take the saved best directly from **140 → 0** in one step.

## Failed experiments

- Keeping raw byte arithmetic `p = (u8 *)(i * 0x64 + gSpritePool);` with a single `if (p[0] != 0 && p[2] != 0 && *(u16 *)(p + 0xC) != 0xFFF)` inside `for (i = 0; i < gSprtCount; i++)`: **3901** (IDO keeps an extra saved register and does not emit the target's per-arm bound recomputation).
- Indexing `gSpritePool[i].field` directly without a `Sprite *p = &gSpritePool[i];` local and without `continue;` guards: **4401** (extra saved register `$s3` and `beql` loop-body layout).
- Testing the saved byte-offset `best.c` under `ido-5.3` without rewriting to a typed `for` loop: **930**.

## Controlled vs single-function evidence

Single-function observation on `func_8023403C` (confirmed exact under both `ido-7.1` and `ido-5.3`); the three `for`-loop variants above were controlled against the same function and compiler profile.
