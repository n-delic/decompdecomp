---
title: IDO 7.1 m2c stepped-cursor do-while loops, temp locals, and duplicate call arguments
kind: function
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: controlled
date: 2026-12-18
---

## Function and compiler

`aero-fighters-assaul` `func_802AD0C8` (264 instructions, N64), compiled with
`ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`.

The saved best (score 202) was an m2c draft with:
- 28 declared locals (`temp_v0`, `temp_v0_6`, `var_v0`, `var_v0_2`, `temp_a0`, `temp_a1..temp_a1_8`,
  `temp_s0..temp_s0_3`, `temp_v0_2..temp_v0_5`, `var_s0..var_s0_5`, plus `sp4C` and `sp48`), inflating
  the stack frame from `-0x50` to `-0xa8`;
- five stepped-cursor `do-while` loops (`var_s0 = arg0; if (count > 0) { do { ... var_s1 += 1; var_s0 += 4; } while (...); var_s1 = 0; }`);
- a stray duplicate second argument `func_80320CE0(temp_a1, temp_a1)` guessed by m2c from the target's
  `lw $a1, OFF($s0); beql $a1, $zero; jal func_80320CE0; move $a0, $a1` delay-slot copy (16 regalloc
  diffs across the four loops);
- two reordered `addiu $a1, $zero, 3; addiu $a2, $sp, 0x48` instructions before `bltz $t7, 0xb4`.

## Source change and measured results (`fast_judge.py` / `compile_and_diff`)

Applying four coupled m2c-cleanup edits together took the saved best from **202 -> 0**:

1. Collapse m2c's `if (D_8032AA80 == 0xC) { var_v0 = 1; } else { var_v0 = 0; } if (var_v0 != 0)` into
   `if ((D_8032AA80 == 0xC) ? 1 : 0)` (removing `var_v0` and `var_v0_2`).
2. Convert all five stepped-cursor `do-while` loops (`var_s0..var_s0_5`) into indexed `for (i = 0; i < count; i++)`
   loops over `((void **)(arg0 + OFF))[i]` / `((u8 **)(arg0 + OFF))[i]`, eliminating all five cursor locals,
   restoring the target's `blezl`/`move $s0, $s2` order, and allowing IDO 7.1 to hoist `addiu $a1, 3; addiu $a2, $sp, 0x48`
   above `bltz $t7`.
3. Inline all single-assignment pure `temp_*` locals (preserving `u8 *` element type for pointer arithmetic and
   writing `ptr + s16_off` for vtable `this`-adjuster calls), shrinking the stack frame from `-0xa8` to `-0x50`
   with `sp4C` at `0x4c($sp)` and `sp48` at `0x48($sp)`.
4. Drop the duplicate second argument on `func_80320CE0(x, x)` -> `func_80320CE0(x)` and its prototype, fixing
   all 16 `$a1` vs `$a0` regalloc rows.

Controlled measurements (all judged with `fast_judge.py` under the exact profile):

| Variant | Score | Notes |
| --- | --- | --- |
| Saved best (`best.c`) | 202 | Frame `-0xa8`, 16 `$a1`/`$a0` diffs, `bltz` reorder |
| Drop `func_80320CE0` 2nd arg + shared `var_s0` + block-scoped `p`/`vt` (`cand1.c`) | 1408 | Inner `p`/`vt` locals keep frame `-0x78` and emit `lw $a0; nop` |
| Drop 2nd arg + `for` with shared `var_s0` + all temps inlined (`cand2.c`) | 420 | Frame `-0x50` exact, `$a1` exact; 4 `addu` swaps + 4 `move $s0,$s2` reorders + `bltz` |
| Same with `do-while` + `ptr + s16` (`cand3.c`) | 400 | 0 regalloc, 0 stack; `move $s0,$s2` + `bltz` remain |
| Indexed `for` (`((void **)(arg0 + OFF))[i]`) with inner `p`/`vt` (`cand4.c`) | 869 | `bltz` hoisting and loop `blezl`/`move` exact; inner `p`/`vt` inflate frame to `-0x70` and break `$a1` |
| Separate `var_s0..var_s0_5` + all temps inlined (`cand5.c`) | 268 | All 4 loops exact; frame `-0x60` and `bltz` reorder remain |
| Combined: bool ternary + indexed `for` + all temps inlined (`ptr + s16`) + drop dup 2nd arg (`cand6.c`) | 0 | Byte-identical (264/264 instructions) |

Automating family: `decomp-repair` `ido_m2c_cursor_loop_inline`.

## Scope of evidence

Controlled measurements on `func_802AD0C8` in `aero-fighters-assaul`. Hypothesis (unconfirmed in
compiler source, since IDO 7.1 is proprietary): under IDO 7.1 `-O2`, every declared scalar/pointer
local reserves a 4-byte stack home slot even when register-allocated, and converting m2c's
stepped-cursor `do-while` loops into indexed `for` loops changes the post-`if` basic block structure
enough for IDO's scheduler to hoist `addiu $a1, 3; addiu $a2, $sp, 0x48` above `bltz`.
