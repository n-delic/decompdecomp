---
title: IDO 4x-unrolled byte sum loop re-rolled and matched under ido-5.3 -O2 -mips1
kind: function
compiler: ido-5.3 -O2 -mips1 -G 0 -non_shared
evidence: observation
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

- Libultra PFS helper `__osSumcalc` in `aero-fighters-assaul` (N64, 31 instructions).
- Project default profile is `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`.
- Target assembly uses IDO's `or rd, rs, $zero` moves and a 4x-unrolled loop (`andi $a3, $a1, 3` remainder prologue + 4-byte `lbu`/`addu` body with one `andi 0xFFFF`).
- Exact compiler and flags: `ido-5.3 -O2 -mips1 -G 0 -non_shared` (matching sibling `__osBlockSum`).

The source change, and the measured result before and after (scores, the judge used):

- `m2c` and the saved best (score 490) kept the peeled `arg1 & 3` remainder loop + 4-byte `loop_4` body. Re-rolling back to the standard 1-element `for` loop (`u16 __osSumcalc(u8 *ptr, s32 length) { s32 i; u32 sum = 0; u8 *tmp = ptr; for (i = 0; i < length; i++) { sum += *tmp++; sum &= 0xffff; } return sum; }`) scored:
  - `ido-7.1 -O2 -mips2` (project default): `625`
  - `ido-7.1 -O2 -mips1 -G 0 -non_shared`: `310`
  - `ido-5.3 -O2 -mips2 -G 0 -non_shared`: `180`
  - `ido-5.3 -O2 -mips1 -G 0 -non_shared`: **`0`** (exact match, verified via `fast_judge.py` and applied via MCP `suggest`).
- Added Rust-only `decomp-repair` family `ido_unrolled_sum_loop` (RetroReversing/decomp-repair#3795): running `decomprepair propose` on the 490 saved best emits the re-rolled `for` loop (`490 -> 0` under `ido-5.3 -O2 -mips1 -G 0 -non_shared`).

Failed experiments that would otherwise be repeated:

- Rewriting the hand-unrolled 4-byte loop in C under IDO `-O2` causes IDO to unroll the 4-byte loop a second time (16x, emitting `subu`/`andi 0xf` and ~90 instructions, scoring 5600–7500).
- Using `u16 sum` without explicit `sum &= 0xffff;` (or `s32` return without `& 0xffff`) scores `200` under `ido-5.3 -O2 -mips1` (missing the final `andi $v0, $v1, 0xffff` in the `jr $ra` delay slot).

What is controlled evidence and what is one function:

- Single-function observation on `__osSumcalc` (`aero-fighters-assaul`), consistent with sibling libultra PFS helper `__osBlockSum` (`ido-5.3 -O2 -mips1`).
