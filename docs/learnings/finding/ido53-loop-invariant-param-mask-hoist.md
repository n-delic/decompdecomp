---
title: IDO 5.3 loop-invariant parameter mask hoisted before while loop avoids $a0 -> $a3 copy
kind: finding
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: observation
date: 2026-12-21
---

## Function & Compiler

- `aero-fighters-assaul` `func_80208650` (31 instructions, N64).
- Project default is `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712` (saved best score **485**).
- Exact match achieved under per-function profile `ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul` (132+ other functions in the same project also use `ido-5.3 -O2`).

## Symptom & Diagnosis

The function walks a `Gfx`-like 8-byte display-list command stream until command `0xB8` (`G_ENDDL`); for command `4` (`G_VTX`), it checks whether `arg0 & 0x7FFFFFFF` falls in `[w1, w1 + (w0 & 0xFFFF))` and returns `1`.

Two compiler/source effects separated the saved best (485) from exact (0):

1. **Compiler version (`ido-7.1` vs `ido-5.3`):** Under `ido-7.1 -O2`, a clean typed `while ((cmd = (arg1->w0 & 0xFF000000) >> 24) != 0xB8)` loop scored **450** because IDO 7.1 folds `srl $v0, $v0, 0x18` directly into `$v0` and hoists `lw $a2, 4($a1)` into a `bnel` backedge delay slot. Under `ido-5.3 -O2`, the exact same C dropped to **120** — reproducing the target's `srl $t6, $v0, 0x18; beq $t6, $t1, exit; move $v0, $t6` and `srl $t9, $v0, 0x18; bne $t9, $t1, loop; move $v0, $t9` idioms.
2. **Hoisting the loop-invariant parameter mask (`120 -> 0`):** With `a = arg0 & 0x7FFFFFFF;` written inside `if (cmd == 4)`, IDO 5.3 `-O2` emitted an extra `move $a3, $a0` before the loop and placed `w1` in `$a2` (score **120**). Hypothesis (unverified in compiler source): writing `u32 a = arg0 & 0x7FFFFFFF;` before the `while` loop lets `uopt` keep `arg0` in `$a0` and allocate `w1` to `$a3` while still sinking `and $v0, $a0, $t3` into the `if (cmd == 4)` block, dropping the score from **120 -> 0**.

## Measured Results (`fast_judge.py`)

- Saved m2c best (`ido-7.1 -O2`): **485**
- Typed `GfxW *arg1` while loop with `a = arg0 & 0x7FFFFFFF;` inside `if (cmd == 4)` (`ido-7.1 -O2`): **450**
- Same C under `ido-5.3 -O2`: **120** (only `move $a3, $a0` + `$a2`/`$a3`/`$a0` regalloc)
- Hoisting `u32 a = arg0 & 0x7FFFFFFF;` before the `while` loop (`ido-5.3 -O2`): **0** (exact; verified via MCP `suggest` and `get_function(section="summary")`)

## Failed Experiments

- Under `ido-7.1 -O2`: `Gfx` struct copy (`g = *arg1++`, 3600), `switch (cmd)` (1975), `u8 cmd` (700), inline `arg1->w0` without `w0` local (1400), and the exact `ido-5.3` source (530).
- Under `ido-5.3 -O2`: `-O3` (120), `u32`/`s32`/`void *` type swaps on `arg0`/`cmd`/`w0`/`arg1` (all 120), `do`/`while` (120), `b1` moving `w1` inside `if` (1045), `while (1)` with `break` (1975).

## Scope & Automation

- Observed on one function (`aero-fighters-assaul/func_80208650`); controlled comparison on the same `ido-5.3 -O2` source shows hoisting the single loop-invariant assignment is the exact 120 -> 0 step.
- Automated by the Rust-only `decomp-repair` family `loop_invariant_local_assign_hoist` (`RetroReversing/decomp-repair#3796`, needs pinning).
