---
title: IDO 5.3 vs 7.1: 12-byte struct copy uses $at/$t9/$at instead of $t8/$t7/$t8
kind: finding
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-14
---

## What the function looked like

A 22-instruction N64 leaf loop (`aero-fighters-assaul` `func_8028DE50`, project default `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`) that stores a `u8` count at `arg0 + 0x1B5` and copies `count` 12-byte records (`Vec3`) from `arg2` into `arg0 + 0x138`:

```mips
lw         $at, 0x0($a1)
.L8028DE70:
addiu      $v0, $v0, 0x1
addiu      $v1, $v1, 0xC
sw         $at, -0xC($v1)
lw         $t9, 0x4($a1)
addiu      $a1, $a1, 0xC
sw         $t9, -0x8($v1)
lw         $at, -0x4($a1)
sw         $at, -0x4($v1)
```

Because IDO interleaves `addiu $a1, $a1, 0xC` between the second word's load and store, m2c splits the 12-byte struct copy into three explicit `s32` word copies with `temp_t9` holding word 1 across the pointer advance.

## The source change and measured results

Measured with the exact app judge (`fast_judge.py` and `compiler_experiments` / `suggest`):

| Source | Compiler | Score | Notes |
| --- | --- | ---: | --- |
| Saved best (explicit 3-word copy + `((arg1 & 0xFFFF) & 0xFF)`) | `ido-7.1 -O2` | 35 | 7 regalloc diffs (`$t8/$a2/$t9` instead of `$at/$t9/$at`) |
| Saved best (explicit 3-word copy + `((arg1 & 0xFFFF) & 0xFF)`) | `ido-5.3 -O2` | 55 | 11 regalloc diffs (`$t9/$a2/$t0`, `$t8`/`$t1`) |
| Clean 12-byte struct copy (`arg0->unk138[i] = arg2[i]`) | `ido-7.1 -O2` | 55 | 11 regalloc diffs (`$t8/$t7/$t8`, `$t6`/`$t9`) |
| Clean 12-byte struct copy (`arg0->unk138[i] = arg2[i]`) | `ido-7.1-ncc -O2` | 55 | 11 regalloc diffs (identical to `ido-7.1`) |
| Saved best with interleaved 3-word copy -> `__repair_words3` struct copy only | `ido-5.3 -O2` | 30 | `$at` matches words 0 & 2; remaining 6 diffs shifted by +1 temp due to `& 0xFFFF` |
| Saved best with `__repair_words3` struct copy + `(arg1 & 0xFF)` (or clean `for` loop) | `ido-5.3 -O2` | **0** | **byte-identical** |

**Key diagnostic signal:** When a target compiled with IDO copies a 12-byte struct using `$at` for words 0 and 2 and `$t9` for word 1 (`lw $at; sw $at; lw $t9; addiu; sw $t9; lw $at; sw $at`), that register allocation is an **IDO 5.3** (`ido-5.3 -O2`) signature. IDO 7.1 (`ido-7.1` and `ido-7.1-ncc`) emits the exact same instructions for the 12-byte struct copy but allocates `$t8/$t7/$t8` instead of `$at/$t9/$at`.

Neither the struct-copy rewrite alone (score 55 on `ido-7.1`, worse than the 35 word-copy best) nor `ido-5.3` alone (score 55 on the word-copy best) beats 35; both are required together to reach 0.

## Automation

`decomp-repair` family `interleaved_stride_word_block_copy` collapses m2c's interleaved-pointer-advance word copies (both `M2C_FIELD` and cast-form) into a single `__repair_wordsN` struct assignment followed by the pointer advance, and pairs it with redundant `((x & 0xFFFF) & 0xFF)` simplification when present.

## Failed experiments that would otherwise be repeated

- 86 prior attempts across 5 agents under `ido-7.1 -O2`: separate temporaries (`w0, w1, w2`), single reused temp `w0`, `Vec3` struct copy (`score 55`), index copy (`score 45`), statement reordering (`35` or `1070`), and `try_local_repairs` (`scratch_role_reuse`, `parameter_carriers`, `dead_copy_source`). None can make `ido-7.1` allocate `$at/$t9/$at` for a 12-byte struct copy.

## What is controlled evidence and what is one function

- Controlled comparison (same C source across `ido-7.1`, `ido-7.1-ncc`, and `ido-5.3` with identical `-O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712` flags): `ido-5.3` allocates `$at/$t9/$at` for a 12-byte struct copy in a loop while `ido-7.1` and `ido-7.1-ncc` allocate `$t8/$t7/$t8`.
- Observed on one function (`aero-fighters-assaul` `func_8028DE50`, 22 instructions).
