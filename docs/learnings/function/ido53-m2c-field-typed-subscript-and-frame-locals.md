---
title: IDO 5.3 frame bloat from extra locals, stray leading float call arg, and M2C_FIELD typed subscript operand order
kind: function
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: observation
date: 2026-12-14
---

## What the function looked like

`aero-fighters-assaul` `func_8029E9BC` (86 instructions, N64). The project default is `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`, where the saved best scored 1270 because IDO 7.1 promotes `f32 arg2` to callee-saved `$f20` (`sdc1 $f20, 0x18($sp)`). Under `ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul`, the saved m2c draft (with 9 local variables, `/*__repair_loop_weight*/do {do {do { var_v1 = 2; } while (0);} while (0);} while (0);`, and a nested `do { do { ... } while (var_v1 != 3); } while (0);`) scored 19:

- 2 register mismatches before `jal func_803207A4`: target has `move $a0, $s0; move $a1, $zero` whereas the saved best had `move $a1, $s0; move $a2, $zero` because m2c guessed `func_803207A4(arg2, arg0, 0)` from the `$f12` reload/spill around the call (`swc1 $f12, 0x38($sp)` in the delay slot).
- 9 stack-offset mismatches: frame was `0x48` instead of target `0x30`, shifting caller-home spills (`$a1` at `0x4C` vs `0x34`, `$f12` at `0x50` vs `0x38`), while `s0` (`0x18`), `ra` (`0x1C`), `sp20` (`0x20`), and `sp2F` (`0x2F`) already matched.

## Source changes and measured results (`fast_judge.py` and app `suggest` under `ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul`)

1. **Fix `func_803207A4` call signature** (`func_803207A4(arg2, arg0, 0)` -> `func_803207A4(arg0, 0)`): **19 -> 9**. Inspecting `func_803207A4`'s assembly confirmed it only reads `$a0` and `$a1`, never `$f12`. This eliminated both register diffs, leaving only the `0x48` vs `0x30` frame size.
2. **Strip unused/redundant m2c locals and `do { } while (0)` scaffolding, and write both loops as natural `for` loops** (`u8 sp2F; s32 var_v1; void *sp20;` — 3 locals instead of 9, with `for (var_v1 = 2; var_v1 >= 0; var_v1--)` and `for (var_v1 = 0; var_v1 != 3; var_v1++)`): **9 -> 5**. Under IDO 5.3 `-O2`, `cfe` reserves stack space for every declared local variable (9 locals -> `0x48`, 5 locals -> `0x38`/`0x40`, 3 locals -> exact `0x30` with `sp2F` at `0x2F($sp)` and `sp20` at `0x20($sp)`). Writing both loops as natural `for` loops also kept `arg2` in `$f12` (spilled to `0x38($sp)`) without any `do { } while (0)` weight scaffolding.
3. **Rewrite scaled `M2C_FIELD` as a typed array subscript** (`M2C_FIELD(arg0 + var_v1 * 4, f32 *, 0x308) += arg2;` -> `((f32 *)(arg0 + 0x308))[var_v1] += arg2;`): **5 -> 0** (exact match, verified in app via `suggest`). `M2C_FIELD(arg0 + var_v1 * 4, f32 *, 0x308)` emitted `addu $v0, $t0, $s0` (scaled index first), whereas `((f32 *)(arg0 + 0x308))[var_v1]` emitted the target's `addu $v0, $s0, $t0` (base first).

Automating step 3: added Rust-only `decomp-repair` family `m2c_field_typed_subscript`.

## Failed experiments that would otherwise be repeated

- Removing `/*__repair_loop_weight*/do {do {do { var_v1 = 2; } while (0);} while (0);} while (0);` alone while keeping m2c's `goto loop_3` / `do { ... } while (var_v1 != 3)` loops regressed **19 -> 1240** (IDO 5.3 promoted `arg2` to `$f20` and saved it with `sdc1 $f20, 0x18($sp)`).
- Keeping `/*__repair_loop_weight*/` before `for (; var_v1 >= 0; var_v1--)` fixed the frame to `0x30` but prevented `uopt` from constant-folding `var_v1 * 4` at loop entry into `addiu $v0, $s0, 8`, leaving `sll $t7, $v1, 2; addu $v0, $s0, $t7` (score 395).
- Writing `(*(f32 *)((s32)arg0 + var_v1 * 4 + 0x308)) += arg2` or `(*(f32 *)((s32)arg0 + (var_v1 << 2) + 0x308)) += arg2` regressed **5 -> 250**.

## Controlled evidence vs. single function

Single-function observation on `aero-fighters-assaul` `func_8029E9BC` (86 insns) under `ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul`. The `m2c_field_typed_subscript` rewrite is isolated and verified on the 5-score seed (`5 -> 0`).
