---
title: IDO 5.3 vs 7.1 masked-field assignment before a branch (delay-slot move fingerprint)
kind: finding
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-16
---

## Symptom

A 138-instruction N64 record-walk loop in a project defaulting to `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712` stalled at score **60** (12 register-only diffs) after accumulating IDO 7.1 scaffolding (`do { rec = arg0; a2 = arg2; a3 = arg3; } while (0);`, manual byte-offset `off += 0x2C`, `(0, ...)` comma expressions, `if (1) {} if (1) {}`, and `((a3 & 4) & 0xFFu)`).

The target loads a 32-bit word into `$s0`, masks the low 12 bits into `$t7`, branches on a precomputed flag in `$fp` with `move $s0, $t7` in the delay slot, compares `$t7` against `0xFFF`, and passes `$s0` as the call argument:

```asm
lw    $s0, ($s5)
andi  $t7, $s0, 0xfff
beqz  $fp, .Lskip
move  $s0, $t7
bne   $t7, $at, .Lcall
move  $a0, $s0
```

Writing the clean, idiomatic `for`-loop over a typed `0x2C`-byte struct array (`id = p->field_0 & 0xFFF; if (arg2 & 0x200) { if (id == 0xFFF) continue; r = lookup(id); ... }`) under `ido-7.1 -O2` matches every saved register (`$s0..$s7`, `$fp`) and `lw $s0, ($s5)`, **except** `ido-7.1` folds the `andi` directly into the `beqz $fp` delay slot and eliminates `move $s0, $t7`:

```asm
lw    $s0, ($s5)
beqz  $fp, .Lskip
andi  $s0, $s0, 0xfff
bne   $s0, $at, .Lcall
move  $a0, $s0
```

Because `ido-7.1` does not spend `$t7` on the `andi`, every subsequent anonymous bit-test temporary (`arg3 & 2`, `arg3 & 4`, `arg2 & 0x400`, `arg3 & 1`, `arg3 & 2`, `arg3 & 4`) shifts down by one register (`$t7..$t2` instead of `$t8..$t3`), scoring **385**.

Switching the compiler to **`ido-5.3 -O2`** on the **exact same clean C** (zero scaffolding) emits `andi $t7, $s0, 0xfff; beqz $fp; move $s0, $t7; bne $t7, $at; move $a0, $s0` and shifts `$t8..$t3` into place, scoring **0 (byte-identical)**.

## Source change and measured result

| Source | `ido-7.1 -O2 ...` | `ido-5.3 -O2 ...` |
| :-- | --: | --: |
| Scaffolded saved best (`do-while`, `off += 0x2C`, `(0, ...)`, `if (1) {}`) | 60 | — |
| Clean `for`-loop (`Entry *p = &arg0->field_8[i]; id = p->field_0 & 0xFFF;`) | 385 | **0** |
| Clean `for`-loop + extra `tmp` (`id = p->field_0; tmp = id & 0xFFF; id = tmp;`) | 90 | 90 |

- No new `decomp-repair` family is needed: the match requires stripping the `ido-7.1` scaffolding back to clean idiomatic C and compiling with `ido-5.3 -O2`.
- Verified with `fast_judge.py --toolchain ido-5.3` (score **0**, byte-identical).

## Failed experiments that would otherwise be repeated

Under `ido-7.1 -O2`, none of the following reached 0:
- Splitting `id = p->field_0; tmp = id & 0xFFF; id = tmp; if (tmp == 0xFFF)` (score **90**; `uopt` allocates user local `tmp` to `$v1` instead of `$t7`, keeping all `$t7..$t2` shifted by 1; adding `((arg3 & 4) & 0xFFu)` reached **25** but never 0).
- Duplicating the mask in `if ((p->field_0 & 0xFFF) == 0xFFF)` (score **170**; CSE uses `$v1` and swaps `$s0`/`$s1`).
- Casting `(u16)(p->field_0 & 0xFFF)` (score **285**; emits `andi $s0, $s0, 0xffff` in the delay slot instead of `move $s0, $t7`).
- Bitfield `u32 id : 12`, `u16`/`s16`/`u32` `id` declarations, `if`/`else` assignment hoisting, `-g3` flag, and declaration-order permutations (all >= 90).

## Evidence scope

- Measured on one 138-instruction N64 record-walk function (`fast_judge.py`).
- Takeaway: when an `ido-7.1 -O2` candidate matches all saved registers and control flow on clean C, but `ido-7.1` folds `andi $sX, $sX, K` into a following branch delay slot where the target emits `andi $tN, $sX, K; beqz ...; move $sX, $tN; bne $tN, ...` (shifting all subsequent `$t` temporaries by 1), test **`ido-5.3 -O2`** on the clean C before trying to recreate the extra `move` with temporaries or scaffolding under `ido-7.1`.
