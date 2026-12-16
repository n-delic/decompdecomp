---
title: IDO 7.1 same-line chained constant store unchain and hoist unlocks $v0/$v1 CSE allocation
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-16
---

## Case

`func_8031D1F0` (53 instructions, N64 object initializer in `aero-fighters-assaul`), compiled with
`ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`.

The saved best (score 45) had 9 register-only diffs:
- `addiu $t0, $zero, 0x20` instead of `addiu $v0, $zero, 0x20` (and its two stores `sh $t0, 0x98($a0)` / `sh $t0, 0x9a($a0)`),
- causing the three subsequent `mfc1` temporaries (`0x76`, `0x78`, `0x7A`) to shift by one register (`$t0/$t2/$t4` → `$t2/$t4/$t6`).

Its source had two interacting artifacts from earlier search passes:
1. Dead parameter-copy scaffolding (`void *arg0; arg0 = arg0_in; arg0_in = 0;`) used to nudge `1` from `$v0` into `$v1`.
2. A parenthesized mixed-signedness chained constant store at the tail of a 6-statement same-line store run:
   `*((s16 *) (((char *) arg0) + 0x9A)) = (*((u16 *) (((char *) arg0) + 0x98)) = 0x20);`

## Source change and measured result

Hypothesis (unconfirmed in proprietary IDO source): under IDO 7.1 `-O2`, a repeated constant written as two separate
stores (`*(s16 *)(p + 0x98) = 0x20; *(s16 *)(p + 0x9A) = 0x20;`) is allocated from the CSE register pool (`$v0`, `$v1`,
...) in source order, while independent stores sharing one source line (as from a C macro expansion) are scheduled in
reverse order by `ugen`/`as1`.

Combining three edits on the saved best:
1. Drop the `arg0_in = 0` parameter-copy scaffold (`void func_8031D1F0(void *arg0)`).
2. Unchain `*(s16 *)(+0x9A) = (*(u16 *)(+0x98) = 0x20);` into two separate `s16` stores `*(s16 *)(+0x98) = 0x20; *(s16 *)(+0x9A) = 0x20;`.
3. Hoist the `0x20` pair before the `0xA4 = 1` store on the same source line (so `0x20` takes `$v0`, `1` takes `$v1`, `$t0/$t2/$t4` are freed for the `mfc1` temps, and same-line reverse scheduling emits `sh 0xA6; sh 0x9C; sh 0xA4; sh 0x98; sh 0x9A`).

Measured with `fast_judge.py` and confirmed via `compile_and_diff` (`setup.py try`):
- Baseline (`best.c`): **45**
- Drop `arg0_in` scaffold alone: **60** (regressed)
- Unchain `0x98`/`0x9A` onto separate lines (keeping `arg0_in` scaffold): **35** (still `$a1` instead of `$v0` and wrong `sh` order)
- Drop `arg0_in` + unchain + hoist `0x20` before `0xA4 = 1` on separate lines: **40** (all registers exact, 4 operand-order rows)
- Drop `arg0_in` + unchain + hoist `0x20` before `0xA4 = 1` on **one source line**: **0** (byte-identical match)

Implemented as Rust-only `decomp-repair` family `same_line_chained_const_store_lift` (RetroReversing/decomp-repair#3483);
`decomprepair run same_line_chained_const_store_lift best.c --function func_8031D1F0` reaches score **0** directly from
the saved 45 baseline.

## Failed experiments

- Changing `u16` to `s16` inside the chained assignment without unchaining: **790–795**.
- Declaring a local `s16 c20 = 0x20;` or `s32 c20 = 0x20;` with multi-line stores in target `sh` order (`0xA6, 0x9C, 0xA4, 0x98, 0x9A`): **60**.
- Struct-field retype (`Obj *arg0`) with multi-line stores: **40** (`0x20` first) or **60** (target `sh` order).
- All 24 multi-line permutations of `{0xA6, 0x9C, 0xA4, (0x98, 0x9A)}`: best **40**.

## Scope

One-function controlled measurement on `func_8031D1F0` (IDO 7.1 `-O2`); generalizes the same-line IDO scheduling rule
already documented in `same_line_store_reverse` and `same_line_run_offset_layout` to lines containing a chained constant
store and `argN_in` parameter-copy scaffolding.
