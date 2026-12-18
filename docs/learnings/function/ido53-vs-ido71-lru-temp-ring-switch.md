---
title: IDO 5.3 vs IDO 7.1 LRU temp-register ring shift after skipped $t5 in switch dispatch
kind: function
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-18
---

## Symptom and compiler

On `aero-fighters-assaul` `func_80206D04` (207 instructions), the project default profile was `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`.

- Saved best (score **225**, 21 regalloc + 4 reordered) had:
  1. A guarded `do { ... } while (var_s2 != sp48)` loop that placed `move $s2, $zero` before `blez $t9, end` instead of in its delay slot.
  2. Manual 36-byte stride arithmetic (`temp = ((*(gPendingSortOrder + var_s2)) + ((*(gPendingSortOrder + var_s2)) << 3)) << 2`) instead of `0x24`-byte struct array indexing (`&gPendingEntryListA[gPendingSortOrder[var_s2]]`).
  3. Four `__fence_var_s1` (`do { do { ... } while (0); } while (0);`) scaffolding blocks and a `__repair_gp` block in `case 4` to keep `var_s1` in `$s1` and `temp_s0` in `$s0`.
- After fixing (1) to a plain `for (var_s2 = 0; var_s2 < sp48; var_s2++)`, (2) to `PendingEntry` (`0x24` bytes) and `TempS0` (`unk8` array of 8-byte records), and (3) by declaring `TempS0 *temp_s0;` at function scope and sharing it across `case 2`, `case 3`, and `case 4` (eliminating all `__fence_var_s1` blocks), `ido-7.1 -O2` reached **110** (207/207 exact instructions, exact order, exact stack frame, 22 register-only diffs):
  - After `case 1` used `$t4` and `$t6` (skipping `$t5` during `(arg0 - gChanRecords) / 728`), `ido-7.1` left `$t5` at the front of the `$t0..$t9` LRU ring, so `case 4` allocated `$t5, (skip $t6), $t7, $t8, $t9, $t1, $t0, $t2, $t3, $t4, (skip $t5), $t6` and the loop latch reload `lw $t5, 0x48($sp)` got `$t5` (replicated into 8 branch delay slots).
  - Target assembly started `case 4` at `$t7` (`$t7, $t8, $t9, $t1, $t0, $t2, $t3, $t4, $t6, $t5`) and loaded `lw $t7, 0x48($sp)` at the loop latch.

## Source change and measured result

1. Clean source (`shared_s0.c`, revision `e234b3d55fe5693783b9`):
   - `PendingEntry` (`0x24`-byte struct) for `gPendingEntryListA`/`gPendingEntryListB` + `for (var_s2 = 0; var_s2 < sp48; var_s2++)` + shared function-scope `TempS0 *temp_s0;` across `case 2`/`3`/`4`: **225 → 110** under `ido-7.1 -O2` (zero `__fence_var_s1` or `__repair_gp` scaffolding; keeping the 4-byte `f32 temp_fv0;` local before `sp48` preserves `sp48` at `0x48($sp)` rather than `0x4C($sp)`).
2. Per-function compiler profile switch (`compiler_experiments` trial `6e59a49ae0644b8b4de9` applied via `suggest`):
   - `ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`: **110 → 0** (207/207 exact byte-identical match).

## Failed experiments under `ido-7.1 -O2`

- Keeping `case 4` `__repair_gp = gChanState; m = var_s1;`: **60** (shifted loop latch to `lw $t7, 0x48($sp)`, but put `gChanState` in `$v0` and left 12 regalloc diffs in `case 4`).
- `prove_chain.py --families all --children 40` (400 variants) on both the 60 and 110 seeds: no improvement.
- `ido-7.1` flag probes on `shared_s0.c`: `-O3` (**110**), `-Wo,-loopunroll,0` (**110**), `-g3` (**910**).
- Retyping `case 1` division as `ChanRecord *` pointer subtraction, `u16 idx` local in `case 4` (**100**, shifted latch `$t5 → $t6` via `$v0`), `continue`-style guard rewrites (**110**), and switch case reorderings (**1025–4355**).

## Takeaway

When a clean `ido-7.1 -O2` candidate matches every instruction, order, and stack slot and differs only in a `$t`-register LRU ring rotation after a skipped temporary (here `$t5` skipped in `case 1` division leaving `$t5` instead of `$t7` at the head of the ring in `case 4` and the loop latch), test `ido-5.3 -O2` with the same flags before spending further time on source-level register steering.
