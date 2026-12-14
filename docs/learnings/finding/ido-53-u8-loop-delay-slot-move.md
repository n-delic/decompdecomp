---
title: IDO 5.3 vs 7.1 u8 for-loop counter mask in branch delay slot
kind: finding
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-14
---

## Symptom

A 52-instruction N64 function in a project defaulting to `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712` stalled at score 20 across 92 attempts (including 25 distinct compiles at score 20).

The target loop increments a `u8` counter in `$s0`, masks it into `$t0`, loads the byte bound into `$t1`, and copies `$t0` back to `$s0` in the `bnez` delay slot:

```asm
lbu        $t1, 0x0($s1)
addiu      $s0, $s0, 0x1
andi       $t0, $s0, 0xFF
slt        $at, $t0, $t1
bnez       $at, .Lloop
or         $s0, $t0, $zero
```

Under `ido-7.1`:
- Writing the natural `u8 i; for (i = 0; i < arg0->count; i++)` emits `lbu $t0, ($s1); addiu $s0, $s0, 1; andi $s0, $s0, 0xff; slt $at, $s0, $t0; bnez $at, .Lloop; nop` (masking `$s0` in place with an empty `nop` delay slot), scoring **220**.
- Working around that with explicit `s32 temp_t0, temp_t1;` locals (`temp_t1 = *(u8 *)arg0; var_s0 = var_s0 + 1; temp_t0 = var_s0 & 0xFF; var_s0 = temp_t0; } while (temp_t0 < temp_t1);`) recovers the `move $s0, <reg>` in the delay slot, but because `temp_t0` and `temp_t1` are user locals, IDO's global allocator assigns them to `$v1`/`$a0` (or `$v0`/`$v1` with a `void` callee prototype) instead of `$t0`/`$t1`. That stalls at **score 20** (4 register-only diffs) under **both** `ido-7.1` and `ido-5.3` — hiding the fact that `ido-5.3` is the real compiler!

Under `ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`, the plain `u8 i; for (i = 0; i < arg0->count; i++)` without `temp_t0`/`temp_t1` directly emits `lbu $t1, ($s1); addiu $s0, $s0, 1; andi $t0, $s0, 0xff; slt $at, $t0, $t1; bnez $at, .Lloop; move $s0, $t0` with all registers matching.

## Source change and measured result

- Saved best (`ido-7.1`, `s32 temp_t0, temp_t1` `do-while` loop + split stack scalars): **score 20** (and also **score 20** when tested unmodified under `ido-5.3`).
- Clean `u8 i; for (i = 0; i < arg0->count; i++)` + `f32 mtx[4][4]` under `ido-7.1`: **score 220** (masks `$s0` in place, `nop` delay slot).
- Same clean `u8` `for`-loop + `f32 mtx[4][4]` under `ido-5.3 -O2`: **score 5** (0 loop/regalloc diffs, only 5 stack-offset diffs from missing 8 bytes of frame).
- Same clean `u8` `for`-loop + `u8 i` declared before `f32 mtx[4][4]` + `f32 dx, dy` locals under `ido-5.3 -O2`: **score 0, byte-identical** (`fast_judge.py` and app `suggest`, zero scaffolding).

## Failed experiments that would otherwise be repeated

- Testing `ido-5.3` on the m2c/saved-best `do-while` loop with `s32 temp_t0, temp_t1` still scored **20** (same `$v1`/`$a0` register diffs), which made `ido-5.3` look no better than `ido-7.1` until the fake `temp_t0`/`temp_t1` locals were stripped.
- Under `ido-7.1`, changing the callee return type from `s32` to `void` only shifted `$a0`/`$v1` to `$v1`/`$v0` (still **20**); removing `temp_t0`/`temp_t1` switched to `$t0` but replaced `move $s0, $t0` with `nop` (**220**).
- `ido-7.1 -g3` scored **80**; `local_weight_ladder`, `run_weight_scope`, and `temporary_hoist` under `ido-7.1` never improved past **20**.

## Evidence scope

- Controlled comparison on the same clean `u8` `for`-loop source between `ido-7.1` (score 220) and `ido-5.3` (score 0) with identical flags (`-O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`), and between the fake-temp `do-while` form (score 20 on both) and the plain `u8` `for`-loop (0 on `ido-5.3`).
- Takeaway: when a target loop ends `lbu $t1; addiu $s0, 1; andi $t0, $s0, 0xFF; slt $at, $t0, $t1; bnez $at; move $s0, $t0` and an `ido-7.1` saved best stalls at score 20 with `$a0`/`$v1` (or `$v1`/`$v0`) from explicit `temp_t0`/`temp_t1` locals, strip the fake locals to a plain `u8` `for`-loop *before* testing `ido-5.3`.
