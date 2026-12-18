---
title: IDO 5.3 arg0 parameter carrier reuse moves reloaded loop pointer from $v1/$a2 to $a0
kind: finding
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
families: [param_a0_carrier_reuse]
date: 2026-12-18
---

## Function and compiler

`aero-fighters-assaul` `func_802DA46C` (70 instructions, N64): checks `arg0->list` (at offset `0x70`) for `NULL`, then loops `var_s0 = 0 .. count - 1` over `0x90`-byte records at `list + 0x14 + var_s0 * 0x90`, calling `func_8022ADA8(dx, dy)` (hypotenuse) and reloading `arg0->list` on each iteration.

- Project default profile: `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712` (saved best scored **140**: `ido-7.1` coalesces `andi $s0, $s0, 0xff` and drops the target's `move $s0, $t8`).
- Actual compiler for this function: `ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul` (saved best scored **30**: all 70 instructions identical except the reloaded list pointer `var_a0` was allocated to `$a2` instead of `$a0` and `addu $v0, $t7, $a2` had swapped operands).

## Source change and measured results

Measured with the standalone app judge (`fast_judge.py`) and confirmed byte-identical in the running app via `suggest` (`get_function(section="summary")` reports `matched; 70 instructions; saved historical score 0`):

| Candidate | Compiler | Score | Notes |
| --- | --- | --- | --- |
| Saved best (3-arg `func_8022ADA8(..., var_a0)`) | `ido-7.1 -O2` | 140 | Missing `move $s0, $t8` + `$a2` vs `$a0` |
| Saved best | `ido-5.3 -O2` | 30 | 6 regalloc diffs (`$a2` vs `$a0` because `var_a0` was passed as 3rd arg in `$a2`) |
| Drop phantom 3rd arg `var_a0` only | `ido-5.3 -O2` | 30 | Moves `var_a0` from `$a2` to `$v1`, still not `$a0` |
| Reuse `arg0` for `var_a0` (`self = arg0; arg0 = temp_v0; ...`), keeping 3rd arg | `ido-5.3 -O2` | 130 | Extra `sw $a0, 0x60($sp)` spill and still uses `$a2` |
| **Combined**: drop phantom 3rd arg `var_a0` + save `arg0` into `self` and reuse `arg0` for `var_a0` | `ido-5.3 -O2` | **0** | **Byte-identical** (moves all 6 `$v1`/`$a2` uses to `$a0` and fixes `addu $v0, $a0, $t7` operand order) |

Hypothesis (unconfirmed in proprietary IDO source): saving the incoming `$a0` parameter into a local carrier (`self = arg0;`) and reusing `arg0` for the loop-reloaded pointer gives IDO 5.3's register allocator the `$a0` preference instead of allocating the next free caller-saved temporary `$v1`, while dropping m2c's phantom 3rd argument (`var_a0` in `$a2`) removes the conflicting `$a2` preference.

Automated in `decomp-repair` as the Rust-only family `param_a0_carrier_reuse` (`RetroReversing/decomp-repair#3597`); verified `decomprepair run param_a0_carrier_reuse best.c --function func_802DA46C` emits the score-0 child as child 0.

## Failed experiments

- Typed `struct Item`/`struct List` `for` loop (`for (i = 0; i < arg0->list->count; i++)`): **140** under `ido-5.3` (IDO CSEs `arg0->list` into `$v1` and omits `move $a0, $v0`).
- All 16 `{t, arg0->list}` first-use polarity combinations on the two-variable form: best **30** (`$v1` vs `$a0`).
- Return type narrowing (`u8`/`s8`/`u16`/`s16`/`u32`): **30** (no effect on `$v1` vs `$a0`).
- `ido-5.3 -O3` (**30**), `ido-5.3 -O2 -g3` (**970**), `ido-5.3 -O2 -mips1` (**4255**), `ido-7.1 -O3` (**140**), `ido-7.1-ncc -O2` (**2072**).

## Controlled evidence vs single function

- Controlled ablation on one 70-instruction IDO 5.3 function (`func_802DA46C`) showing neither dropping the phantom 3rd argument alone (30 -> 30) nor reusing `arg0` alone (30 -> 130) improves the score, while applying both together reaches score **0** (`decomprepair run param_a0_carrier_reuse` child 0).
