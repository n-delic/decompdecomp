---
title: IDO 7.1: shifting a named counter temporary onto the loaded word fixes $v0/$v1/$a1 vs $t6-$t8 allocation
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
families: [counter_temp_to_load_local]
date: 2026-12-14
---

## Symptom and compiler

Compiler: `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712` (N64, `aero-fighters-assaul` `func_8022337C`, 28 instructions).

A display-state pop routine checks a `u8` depth counter (`gDisplayStateStackDepth`), decrements it, loads a 32-bit word from a table indexed by the new depth, populates a 16-byte stack struct (`loc`), and passes `&loc` to a helper.

With the saved best (score 40, 8 register-allocation rows):
- The target puts `&gDisplayStateStackDepth` in `$a1`, `lbu` in `$v1`, `depth - 1` in `$t6` (delay slot of `bnez`), `andi` in `$t7`, `sll` in `$t8`, the table address and loaded word in `$v0`, and `0xFFFF` in `$t9`.
- The candidate put `depth - 1` in `$v0`, `andi` in `$t6`, `sll` in `$t7`, and the table load in `$t8`.

## Source change and measured result

Moving the named `s32` local from the decremented counter onto the loaded word (and simplifying the redundant `(t & 0xFF)` mask on the `u8` counter) closed all 8 register differences in one edit:

```c
// Before (score 40):
t = gDisplayStateStackDepth - 1;
gDisplayStateStackDepth = t;
loc.a = *(s32 *)((s8 *)&gDisplayStateStack + ((t & 0xFF) * 4));

// After (score 0, byte-identical):
gDisplayStateStackDepth--;
t = *(s32 *)((s8 *)&gDisplayStateStack + (gDisplayStateStackDepth * 4));
loc.a = t;
```

Measured with `fast_judge.py` and confirmed byte-identical (`score 0`) via `compile_and_diff`:
- Baseline (`best.c`): 40 (8 regalloc diffs)
- Dropping only the spurious `&gDisplayStateStackDepth` second arguments on the two calls: 40 (unchanged)
- Shifting `t` to the loaded word while keeping `(gDisplayStateStackDepth & 0xFF)`: 35
- Shifting `t` to the loaded word and dropping the redundant `& 0xFF` mask (or writing `gDisplayStateStack[gDisplayStateStackDepth]`): **0**
- Removing the `s32` local altogether (`loc.a = gDisplayStateStack[gDisplayStateStackDepth]`): 72 (stack struct shifts from `0x1c($sp)` to `0x20($sp)`, and only two global registers remain so `lbu` takes `$v0` and `&depth` takes `$v1` instead of `$v1`/`$a1`)

Hypothesis (not confirmed in IDO source): `uopt` assigns a named `s32` local to a global register (`$v0`), pushing the other two cross-block values (`lbu` and `&depth`) to `$v1` and `$a1` while leaving the unnamed `gDisplayStateStackDepth--` arithmetic in local temporaries `$t6`/`$t7`/`$t8`.

## Failed experiments

- Changing `t` to `u8`, hoisting the decrement before `if`, chaining `gDisplayStateStackDepth = t = ... - 1`, reordering `loc.a`/`loc.b`/`loc.c`, swapping declaration order, or dropping only the spurious second call argument all stayed at 40–235.
- Testing `ido-5.3 -O2` produced identical scores (72 on the no-local version, 238 on `--gDisplayStateStackDepth`).

## Scope and automation

Single-function verified result on `func_8022337C` with controlled ablations above. Automated as the Rust-only `decomp-repair` family `counter_temp_to_load_local` (PR #3284), verified to produce a score-0 child directly from `best.c`.
