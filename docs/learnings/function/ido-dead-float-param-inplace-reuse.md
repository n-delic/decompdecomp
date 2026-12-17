---
title: IDO dead float parameter in-place reuse frees $f0 for float constants
kind: function
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: observation
date: 2026-12-17
families: dead_param_inplace_reuse
---

What the function (or case) looked like and the exact compiler and flags:
`func_802096F4` (136 instructions, HSV-to-RGB conversion, Aero Fighters Assault) compiled with
`ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`.
The saved best (score 135) had 27 FP register-allocation differences and zero structural,
instruction-order, or stack differences: target held the scaled hue (`arg0 * 6.0f`) in `$f12` and
the `1.0f` constant in `$f0`, whereas the saved best allocated `temp_fa0 = arg0 * 6.0f;` to `$f0`
and pushed `1.0f` into `$f2`, cascading across every case of the 6-arm `switch`.

The source change, and the measured result before and after (scores, the judge used):
In the saved best, `arg0` was dead after `temp_fa0 = arg0 * 6.0f;` inside a `do { ... } while (0);`
fence, and `temp_fa0` was read in `(s32) temp_fa0` and all six switch cases afterwards. Rewriting
`temp_fa0 = arg0 * 6.0f;` in-place as `arg0 = arg0 * 6.0f;`, replacing all subsequent uses of
`temp_fa0` with `arg0`, and removing the `f32 temp_fa0;` declaration kept the scaled value in
`$f12` and freed `$f0` for `1.0f`, matching byte-identically in one edit (135 -> 0 on the exact
app judge `fast_judge.py` and `compile_and_diff`).

Why existing families missed it:
`source_variable_reuse` and `consumed_value_reuse` only scan local variable declarations (never
function parameters), and `consumed_value_reuse` also rejects any enclosing `do { ... } while (0);`
block and restricts replacement to within the enclosing block. The new Rust-only `decomp-repair`
family `dead_param_inplace_reuse` (RetroReversing/decomp-repair#3589) handles same-typed dead
function parameters and permits one-shot `do { ... } while (0);` fences; running it on the
starting `best.c` emits 1 child that scores 0 (135 -> 0).

Failed experiments that would otherwise be repeated:
Prior agents tried declaring a separate `f32 one = 1.0f;` local, reordering constant uses, and
rewriting the function from scratch without the `do { ... } while (0);` wrapper (scores 150–670);
none moved `1.0f` back into `$f0` while `temp_fa0` still occupied `$f0`.

What is controlled evidence and what is one function:
One-function observation on `func_802096F4` under `ido-7.1 -O2`, verified as an isolated single-step
edit (135 -> 0) and reproduced automatically by `decomprepair run dead_param_inplace_reuse`.
