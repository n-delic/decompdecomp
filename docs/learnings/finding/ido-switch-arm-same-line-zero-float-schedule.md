---
title: IDO switch-arm float zero schedules last when assignments share one source line
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: controlled
date: 2026-12-14
---

What the function (or case) looked like and the exact compiler and flags:

`func_80313374` in `aero-fighters-assaul` (162 instructions, IDO 7.1 `-O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`). A 6-arm `switch` assigns four spilled `f32` locals (`sp2C, sp28, sp24, sp20`) in every arm. Five sibling arms (`case 3, 4, 1, 2, 6`) assign them in order `sp2C, sp28, sp24, sp20`, and the saved best (score 30) had `case 7` in the target's scheduled store order `sp2C = D_80347124; sp24 = 450.0f; sp20 = 270.0f; sp28 = 0.0f;` (6 register-only diffs: `$f10/$f16/$f18` rotated vs target `$f16/$f18/$f10`).

The source change, and the measured result before and after (scores, the judge used):

1. Reordering `case 7` to match its five sibling arms (`sp2C = D_80347124; sp28 = 0.0f; sp24 = 450.0f; sp20 = 270.0f;`) on separate lines stayed at score 30 (exact judge), but fixed all four float registers (`$f8, $f10, $f16, $f18`) and left only a 2-instruction schedule swap (`mtc1 $zero, $f10` before `mtc1 $at, $f18`, and `swc1 $f10, 0x28($sp)` before `swc1 $f18, 0x20($sp)`).
2. Joining those four reordered assignments onto a single source line (`sp2C = D_80347124; sp28 = 0.0f; sp24 = 450.0f; sp20 = 270.0f;`) dropped score **30 -> 0** (byte-identical in `fast_judge.py` and the app's `compile_and_diff`).

Controlled evidence (`cc -S` and `as1` test):

Dumping `ugen` output with `ido-7.1/cc -O2 -mips2 ... -S` showed `.loc` directives between the four `l.s`/`li.s` + `s.s` pairs on separate lines. Removing the intervening `.loc` directives in the `.s` file and assembling with the same `ido-7.1/cc -c` (`as1`) caused `as1` to schedule the shorter 2-instruction `0.0f` chain (`mtc1 $zero, $f10; swc1 $f10, 0x28($sp)`) after both 3-instruction `lui + mtc1 + swc1` chains, matching the target bytes identically while keeping `ugen`'s source-order register `$f10`.

Failed experiments that would otherwise be repeated:

- All 24 statement orders of `case 7` on separate lines: best 30 (`C840` and `C408`).
- Replacing `D_803470F8..D_80347124` externs with float literals (`750.0f` etc.), switching `func_80318D84`/`func_80318C1C` to `f32` prototypes, `0` / `0.0` / `(f32)0` spellings, `f32` temporary for `0.0f`, `ido-5.3 -O2`, `ido-7.1 -O3`: all 30.
- `struct` / `f32 a[4]` forms, `ido-7.1-ncc`, `-mips1`: 919–4570.

What is controlled evidence and what is one function:

The `.loc` / same-line scheduling rule is controlled (same statements and `ugen` instructions, only `.loc` line boundaries removed). The decomp-repair family `switch_arm_same_line_order` aligns a disagreeing `switch` arm's independent assignment run to its sibling arms' order and joins the run onto one source line.
