---
title: IDO 7.1 CSE-spills a repeated symbol argument to 0x24($sp) only when no explicit spXX local is declared
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-11
---

What the function (or case) looked like and the exact compiler and flags:

An N64 C++ constructor (49 instructions, `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`)
that allocates an object if `arg0 == NULL`, calls three member constructors and five array-member helper calls, the last
three passing the same callback function pointer (`func_A`). The target frame is `0x28` with `sw $a3, 0x24($sp)` before
the first of the three calls and `lw $a3, 0x24($sp)` in the delay slots of the second and third calls.

The saved best (score 2) kept m2c's explicit `void *sp24; sp24 = func_A;` local and added an unused `s32 pad;` before it:
- without `s32 pad;`, the frame matched (`0x28`), but `sp24` landed at `0x20($sp)` instead of `0x24($sp)` (score 3);
- with `s32 pad;`, the spill offset matched (`0x24($sp)`), but the frame grew to `0x30` (score 2).

The source change, and the measured result before and after (scores, the judge used):

Removing both the unused `s32 pad;` and the explicit `void *sp24;` local — passing `func_A` directly as the 4th argument
to all three helper calls — went 2 -> 0 (byte-identical, standalone app judge and live `compile_and_diff`). Without a
user local reserving a stack slot, IDO 7.1's optimiser CSE-spills the repeated symbol address into the compiler temporary
slot at `0x24($sp)` inside the `0x28` frame.

Automated in `decomp-repair` as the Rust-only `symbol_arg_local_inline` family (`RetroReversing/decomp-repair#2865`),
which inlines a single-assignment symbol/address local into all its read-only uses and emits a combined child that also
drops any unused local declarations in the same function (since dropping either alone regresses or leaves the frame
oversized).

Failed experiments that would otherwise be repeated:

Prior sessions tried 24 explicit patches and 84 automatic repair trials on the saved best while keeping `sp24`: `s16 pad`,
`u8 pad[1/2/4/8]`, `f64 pad`, `pad` declared after `sp24`, two pads, and typing `sp24` as a function pointer (all scored
2, 3, or 5 — none produced frame `0x28` with spill at `0x24`).

What is controlled evidence and what is one function:

One function verified byte-identical in both the standalone judge and the live app (`func_80289710`, score 2 -> 0); the
same frame/spill conflict was noted on sibling constructors in the same project.
