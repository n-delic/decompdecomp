---
title: IDO 7.1 switch field-readback temporary and address local must be folded together to shrink frame
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: observation
date: 2026-12-11
---

What the function (or case) looked like and the exact compiler and flags:

- 71-instruction N64 setup function compiled with `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`.
- Saved best was stuck at score 11 with every instruction matching except the stack frame size (`addiu $sp, $sp, -0x30/+0x30` vs target `-0x28/+0x28`) and the resulting +8 shift on caller-homed `$a2`/`$a3` and stack-passed arguments.
- The saved best declared two user locals: an address temporary `u8 *sp20 = arg0 + 0xC;` and a multi-definition call-result temporary `s32 temp;` reused in two `switch` cases (`case 1: temp = f(sp20); *(s32 *)(arg0 + 0xF0) = temp; if (temp != 0) ...`, `case 2: temp = g(); *(s32 *)(arg0 + 4) = temp; if (temp == 0xFFFF) ...`).

The source change, and the measured result before and after (scores, the judge used):

- Removing BOTH user locals together — inlining `arg0 + 0xC` at all uses AND folding `temp = call(); field = temp; if (temp op K)` into direct `field = call(); if (field op K)` in both `switch` cases — dropped the frame from `-0x30` to `-0x28` and kept the CSE spill of `arg0 + 0xC` at `0x20($sp)`.
- Measured with the app's exact judge (`fast_judge.py` and `compile_and_diff`): **11 -> 0** (byte-identical match, zero scaffolding).
- Automated in `decomp-repair` `frame_copy_local_fold` (`RetroReversing/decomp-repair#2935`): updated `assignments()` to advance past `case K:` / `default:` / goto labels and added `fold_field_readback_locals` to the sequential clean-local pass; verified `decomprepair run frame_copy_local_fold` reaches score 0 from the score-11 saved best in one step.

Failed experiments that would otherwise be repeated:

- Removing only `sp20` (keeping `s32 temp`): regressed **11 -> 14** (frame stayed `-0x30` and the CSE spill moved from `0x20($sp)` to `0x24($sp)`).
- Removing only `temp` via direct store-then-read (keeping `u8 *sp20`): regressed **11 -> 14** (frame stayed `-0x30`, spill moved to `0x24($sp)`).
- Removing both `sp20` and `temp` by writing assignment-inside-`if` (`if ((*(s32 *)(arg0 + 0xF0) = f(...)) != 0)` and `if ((*(s32 *)(arg0 + 4) = g()) == 0xFFFF)`): regressed **11 -> 14** (frame stayed `-0x30`). In IDO 7.1 `cfe`, an assignment inside an `if` condition allocates a 4-byte compiler temporary in the frame (hypothesis, confirmed by ablating each case independently: one assign-in-if gave `-0x28`, two gave `-0x30`).
- Replacing `switch` with `if / else if`: regressed **11 -> 734** (`switch` is required for the target branch layout).
- Compiling under `ido-7.1-ncc` (`edgcpfe`): stayed at score **11** (frame still `-0x30`).

What is controlled evidence and what is one function:

- Single-function observation verified with the app's exact judge (`fast_judge.py` and `compile_and_diff`) and isolated ablation of each local and each `switch` case.
- The `frame_copy_local_fold` repair (`RetroReversing/decomp-repair#2935`) is covered by unit tests and verified end-to-end on the saved best (11 -> 0).
