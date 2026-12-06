---
title: loop held scalar pointer per statement blocks
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: observation
date: 2026-12-06
---

What the function (or case) looked like and the exact compiler and flags: a 159-instruction N64 menu task (KMC GCC
2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2 -g`) whose loop clears a bit of a global flag word before a call and sets it again
after another. The target keeps the flag word's address in a saved register (`lui $s3; addiu $s3` before the loop,
after the address of a table the loop indexes and before the address of an array it clears) and does
`lw/and/sw 0($s3)` and `lw/ori/sw 0($s3)` through it. Written as `D_flags &= ~0x100;` and `D_flags |= 0x100;` the
compiler addresses the global with `lui $at` each time and holds nothing.

The source change, and the measured result before and after (scores, the judge used): the saved best (945) reached the
register with a pointer to itself (`fl = &gFlags` after `#define gFlags (*fl)`: an uninitialised pointer, not a
program). A pointer local at the head of the function (`s32 *fl = &gFlags;`, what `held_symbol_pointer` writes) keeps
the address but builds it before the table's: `$s3` where the target has `$s7`, 4 rows apart. One block per use,
`{ s32 *f1 = &gFlags; *f1 &= ~0x100; }` and `{ s32 *f2 = &gFlags; *f2 |= 0x100; }`, gives cse one address to share;
loop.c hoists it in the order of the first use, which is the target's. 945 -> 320 for that and the table index
(`slots * 4 + i`, not `* 5`: a wrong constant), then exact once the function's profile had `-g` (the judge without `-g`
fills the delay slots the target leaves empty: 157 instructions against 159). decomp-repair `loop_held_scalar_pointer`
writes the per-statement blocks from the target's assembly.

Failed experiments that would otherwise be repeated: one pointer assigned twice inside the loop (`fl = &g;` before each
use) is recomputed after each call and not hoisted; a pointer assigned once inside the loop is not hoisted either; the
head-of-function pointer only reorders the prologue.

What is controlled evidence and what is one function: one function. The standalone judge (`fast_judge.py`) cannot
verify data of a raw overlay slot ("multiple ROM overlays cover this address"): compiling the candidate with
`compile_snippet` and the app's flags, then comparing normalised rows with the target's assembly, found the shape;
only the app's `compile_and_diff` and `compiler_experiments` judged it.
