---
title: IDO 7.1 single-use &SYMBOL address local fold and declaration order across blank lines
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: controlled
date: 2026-12-11
---

What the function (or case) looked like and the exact compiler and flags:

A 73-instruction N64 graphics-task scheduler function built with IDO 7.1 `-O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`. The saved best scored 2: every instruction, register, and spill offset (`0x14($sp)` for `$ra`, `0x1c($sp)`, `0x20($sp)`, `0x24($sp)`) already matched the target, and only `addiu $sp, $sp, -0x30` / `0x30` differed from the target's `-0x28` / `0x28`. It declared five locals: a search-introduced single-use symbol-address pointer (`M2C_UNK *__base_D_...; __base_D_... = &D_...; do { err(__base_D_...); } while (0);`), `sp24`, `sp20`, and two `__repair_phase_*` temporaries separated from the first three declarations by blank lines.

The source change, and the measured result before and after (scores, the judge used):

Measured with the app's judge (`fast_judge.py` and `compile_and_diff`):
1. Inlining the single-use `&SYMBOL` address local (`__base_D_... = &D_...;` -> `&D_...` at its call site) shrinks the IDO 7.1 frame from `0x30` to `0x28`, but in the original declaration order `(sp24, sp20, t1, t2)` the spill slots shift and the score regresses from 2 to 6.
2. Combining that fold with moving the first surviving local (`sp24`) to the end of the declaration list `(sp20, t1, t2, sp24)` restores the exact spill slots (`0x24`, `0x20`, `0x1c`) with frame `0x28` and scores **0** (byte-identical).

`frame_copy_local_fold` in `decomp-repair` previously emitted 0 children on the saved best for two reasons: `address_form` only matched `base + CONST` (not `&SYMBOL`), and `reorder_declarations` stopped at the first blank line between declarations. After extending `frame_copy_local_fold` (decomp-repair PR #2868), `decomprepair run frame_copy_local_fold` emits 6 children on the saved score-2 source and child 4 scores **0** directly in `fast_judge`.

Failed experiments that would otherwise be repeated:

- Dropping `sp24` instead of `__base_D_...` (`plain.c` / `scaffold_strip`): score 6 (frame stays `0x30`, spills shift by 4 bytes).
- Dropping both `__base_D_...` and `sp24` (3 locals, all 6 declaration orders, with and without `do { } while (0)`): best score 2 (frame `0x30` or shifted slots).
- Dropping `t2` as well (2 or 3 locals): score 40–50 (register allocation flips `$v0`/`$v1`).
- Dropping `__base_D_...` without reordering the 4 surviving locals: score 6 (worse than 2, so a greedy single-step search never accepts the fold alone).

What is controlled evidence and what is one function:

The 24 declaration-order permutations of the 4-local fold, the 6 permutations of the 3-local fold, and the `frame_copy_local_fold` child replay (2 -> 0 on child 4) were measured through the exact IDO 7.1 judge on this one function.
