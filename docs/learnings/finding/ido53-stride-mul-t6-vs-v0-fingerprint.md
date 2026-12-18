---
title: IDO 5.3 vs 7.1 non-power-of-two struct-stride multiply register ($t6 + move $v0,$t6 vs move $at,$v0 + $v0)
kind: finding
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-18
---

## Symptom

A 71-instruction N64 record-pool helper in a project defaulting to `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712` stalled at score **285** after accumulating raw `u32` pointer arithmetic, `do { } while (0)` fences, and bogus `0xFFFFu` bitmask scaffolding.

In the target assembly, indexing `gPool[arg0]` (where `arg0` is a `u8` parameter reloaded from its stack home into `$v0` and `sizeof(Record) == 0xB4`) computes the strength-reduced stride multiply into `$t6`, leaving `$v0` intact during the shifts/adds, and then copies `$t6` into `$v0` just before the conditional branch:

```asm
lbu    $v0, 0x23($sp)
lui    $a1, %hi(gPool)
addiu  $a1, $a1, %lo(gPool)
sll    $t6, $v0, 2
subu   $t6, $t6, $v0
sll    $t6, $t6, 2
subu   $t6, $t6, $v0
lw     $t7, ($a1)
sll    $t6, $t6, 2
addu   $t6, $t6, $v0
sll    $t6, $t6, 2
addu   $v1, $t7, $t6
lbu    $a0, 0xad($v1)
addiu  $at, $zero, 0x11
move   $v0, $t6
beql   $a0, $at, .Lmerge
sw     $zero, 0xa8($v1)
jal    helper
sw     $t6, 0x18($sp)
```

Writing clean, idiomatic C (`extern Record *gPool;` with `gPool[arg0].field` and exact callee prototypes) under **`ido-7.1 -O2`** matches the frame (`0x20`), control flow, and every instruction except that `ido-7.1` computes the strength-reduced multiply in-place in `$v0` by saving the index into `$at` first, omitting `move $v0, $t6`, and shifting every subsequent round-robin `$t` temporary down by one register (`$t6..$t7` instead of `$t7..$t8`, score **330**):

```asm
lbu    $v0, 0x23($sp)
lui    $a1, %hi(gPool)
addiu  $a1, $a1, %lo(gPool)
move   $at, $v0
sll    $v0, $v0, 2
subu   $v0, $v0, $at
sll    $v0, $v0, 2
subu   $v0, $v0, $at
lw     $t6, ($a1)
sll    $v0, $v0, 2
addu   $v0, $v0, $at
sll    $v0, $v0, 2
addu   $v1, $t6, $v0
```

Switching the compiler to **`ido-5.3 -O2`** on the **exact same clean C** (zero scaffolding) emits `sll $t6, $v0, 2; subu $t6, $t6, $v0; ...; move $v0, $t6` and puts every `$t` temporary into place, scoring **0 (byte-identical)**.

## Source change and measured result

| Source | `ido-7.1 -O2 ...` | `ido-5.3 -O2 ...` |
| :-- | --: | --: |
| Scaffolded saved best (`u32 gPool`, raw offsets, extra/missing call args) | 285 | — |
| Clean typed `Record *gPool` with `gPool[arg0]` and exact call arities | 330 | **0** |

- No new `decomp-repair` family is needed: the gap was the compiler profile (`ido-7.1` -> `ido-5.3`) plus restoring the typed struct pointer and callee arities.
- Verified with `fast_judge.py --toolchain ido-5.3` and applied via `suggest` (score **0**, byte-identical).

## Failed experiments that would otherwise be repeated

Under `ido-7.1 -O2`, none of the following moved the multiply from `$v0` to `$t6`:
- Typing callee prototypes explicitly (`void helper(u8)` etc.): **330** (identical output).
- Explicit `(u32)arg0` index cast or `gPool + arg0` pointer arithmetic: **330** (identical output).
- `(s32)arg0` index cast: **1270**; caching `Record *e = &gPool[arg0]` in a local: **4187**; duplicating the post-`if` store into an `else` arm: **645**; `extern Record gPool[]`: **3990**.

## Evidence scope

- Measured on one 71-instruction N64 audio-pool function (`fast_judge.py` and app `suggest` judge).
- Takeaway: when clean struct-indexed C under `ido-7.1 -O2` matches the frame and control flow but emits `move $at, $v0; sll $v0, $v0, 2; subu $v0, $v0, $at; ...` where the target emits `sll $t6, $v0, 2; subu $t6, $t6, $v0; ...; move $v0, $t6` (shifting all following `$t` registers by 1), test **`ido-5.3 -O2`** on the clean C immediately.
