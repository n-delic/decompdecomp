---
title: IDO -O2 4x-unrolled do-while keeps pointer step in branch delay slot
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: controlled
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

`aero-fighters-assaul` `func_802A9F70` (N64, 108 instructions), built with `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712` (the same behavior was also observed under `ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul` and `ido-7.1 -O3`). The function initializes a `0x71E8`-byte game-state struct, including three consecutive `s32[75]` arrays (`+0x68B4`, `+0x69E0`, `+0x6B0C`) initialized in a 75-iteration loop (`3 + 4 * 18` after IDO's 4x loop unrolling).

The saved best (score 773 under `ido-7.1 -O2`) had three issues: `systemHeapMalloc(0x71E8)` typed `void` with an unread `unset_v0`, explicit pointer locals (`sp30`, `sp2C`, `sp28`, `sp24`, plus duplicate `temp_a0*` copies) that inflated the frame from `0x38` to `0x60` (or `0x48` with only `sp24..sp30`), and a manually unrolled 2-local goto loop (`var_a0` + `var_v0`) whose second local shifted the 4 compiler spill slots down by 4 bytes (`0x20..0x2c` vs target `0x24..0x30`).

The source change, and the measured result before and after (scores, the judge used):

1. Typing `void *systemHeapMalloc(M2C_UNK);`, removing the explicit `sp24..sp30` / `temp_a0*` locals (passing `((u8 *)arg0) + OFFSET` directly so IDO CSEs them into compiler spill slots), and replacing the 2-local unrolled loop with a single-counter struct loop reduced the frame to `0x38` with all 4 spill slots at `0x24..0x30` (zero stack diffs).
2. With `for (i = 0; i < 75; i++)`, both `ido-7.1 -O2` and `ido-5.3 -O2` unrolled the loop with the induction pointer starting 4 bytes earlier (`addiu $v0, $s0, 8`, stores at `0x68b8..0x68c0($v0)`) and hoisted `addiu $v0, $v0, 0x10` before the 4th unrolled iteration's stores (`0x68a4/0x69d0/0x6afc($v0)`): `fast_judge.py` score **1070** (11 operand, 2 reordered).
3. Changing only the loop form from `for (i = 0; i < 75; i++) { ... }` to `i = 0; do { ... i++; } while (i < 75);` made IDO start `$v0` at `$s0 + 0xC`, store at `0x68b4..0x68c0($v0)`, and keep `addiu $v0, $v0, 0x10` in the `bne` delay slot: `fast_judge.py` score **0** under both `ido-7.1 -O2` and `ido-5.3 -O2`.
4. Added as JSON repair rule `counted_for_to_do_while` in `RetroReversing/decomp-repair#3915`.

Failed experiments that would otherwise be repeated:

- On the `for` loop (all scored **1070** under `ido-7.1 -O2` via `fast_judge.py`): `u32 i`, `i != 75`, `++i`, `while (i < 75)`, reordering the three array stores (`C,A,B` or `A,C,B`), and switching to `ido-7.1 -O3` or `ido-5.3 -O2`.
- Raw byte-offset pointer arithmetic inside the `for` loop (`*(s32 *)((s32)arg0 + i * 4 + 0x68B4)`) scored **8311**.

What is controlled evidence and what is one function:

- Controlled A/B comparison on `func_802A9F70`: holding all other code identical, only changing `for (i = 0; i < 75; i++)` to `i = 0; do { ... i++; } while (i < 75);` moved the score from **1070** to **0** on both `ido-7.1 -O2` and `ido-5.3 -O2`.
- Single-function observation so far; the underlying cause (IDO uopt's induction-variable base and scheduling of the unrolled pointer step between `for` and `do-while`) is a hypothesis inferred from the emitted MIPS assembly.
