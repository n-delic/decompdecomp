---
title: rugrats func 80122f84 comma return chain
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: observation
date: 2026-12-06
---

What the function (or case) looked like and the exact compiler and flags:
`func_80122F84` in `rugrats-in-paris` (36 instructions, MIPS N64). Default project flags were `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2` (saved m2c draft score 485), while 9 of 10 nearest matched neighbours used `-g` (where the same draft scored 325, fixing the epilogue `addiu $sp, 0x18; jr $ra; nop`). The saved m2c draft collapsed a multi-exit 0/1 task-status check into one `do { if (... && (... || (var_v0 = 1, ...) && (..., var_v0 = 0, ...) && ...)) { var_v0 = 0; } } while (0); return var_v0;` with an unread `var_v0_entry = 1;`.

The source change, and the measured result before and after (scores, the judge used):
Unpacked the m2c comma-assignment return-flag chain into early returns, keeping the `arg0->unk10 == 3` check as a nested `if (...) { ... }` block before the final `return 1;`, and applied `-g` via `suggest`:
- Saved draft under `-O2`: 485 (`fast_judge.py` / app judge)
- Saved draft under `-O2 -g`: 325 (`fast_judge.py`)
- Unpacked early-return C with nested `if (arg0->unk10 == 3) { ... } return 1;` under `-O2 -g`: **0 (byte-identical)** (`fast_judge.py` and app `suggest` match)
- Automated as Rust-only repair family `comma_return_chain` in `RetroReversing/decomp-repair#2665`, which produces the exact 0-score child directly from the saved m2c draft.

Failed experiments that would otherwise be repeated:
- Flat early returns (`if (arg0->unk10 != 3) return 1; ... if ((unk8->unk124 & 0x20) != 0) return 0; return 1;`) scored 810 under `-O2 -g`: without a branch label before the final `return 1;`, GCC 2.7.2 folded the tail test into `sltiu $v0, $v0, 1` instead of `beqz $v0, epilogue; addiu $v0, $zero, 1; move $v0, $zero`.
- Nesting `if (node != NULL) { ... } return 0;` instead of `if (arg0->unk10 == 3) { ... } return 1;` scored 400 under `-O2 -g` (inverted final branch polarity / `sltiu`).
- Keeping the m2c comma chain and changing `var_v0_entry = 1;` to `var_v0 = 1;` regressed from 325 to 587 under `-O2 -g` because `var_v0` became live across `findTaskByMaskedId` and spilled to `$s1`.

What is controlled evidence and what is one function:
One function (`rugrats-in-paris/func_80122F84`) confirmed exact with both `fast_judge.py` and the live app judge; `comma_return_chain` unit-tested on both the `do { if (...) } while (0);` m2c shape and negative controls in `RetroReversing/decomp-repair#2665`.
