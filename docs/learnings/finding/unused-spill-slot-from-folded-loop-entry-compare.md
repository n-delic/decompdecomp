---
title: An unused 8-byte frame slot is a spilled pseudo whose only reference is a combine USE
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: observation
date: 2026-12-07
---

What the function (or case) looked like and the exact compiler and flags:

A 740-instruction N64 texture-rectangle display-list builder (KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2 -g`),
at score 25: every instruction and register matched, only the frame differed (0x90 target, 0x88 candidate; the last
reload spill slot at 0x64 against 0x5c). Spill slots are 8 bytes apart (0x1c byte, 0x24, 0x2c, ...), and both builds
leave slots nobody loads or stores: the target two, the candidate one.

Reading the candidate's `-dg` dump (`passes.py --save`): reload's `alter_reg` gives every pseudo with no hard register,
references and no constant or memory equivalence its own slot, in pseudo-number order. The unused one belonged to
pseudo 678, the `slt` result of the loop-entry test `i < chunks - 1` that loop.c emits; with `i = 0` known, combine
folds the test into the branch and leaves only `(use (reg 678))`. Global allocation gives that pseudo no register
(it has no conflicts and no real uses), so it gets a slot that the final code never touches.

So a frame that is 8 bytes larger with identical code means the original had one more such dead pseudo: most likely
one more comparison or value that combine folded away and left as a USE, not an extra user variable or array.

The source change, and the measured result before and after (scores, the judge used):

No match yet. Unused arrays (`s32 pad[2]`, at the top or beside the address-taken local) score 31: GCC 2.7.2 puts
them before the address-taken local, which moves it from 0x10 to 0x18, and before the spill slots.

Failed experiments that would otherwise be repeated:

All `fast_judge`, from 25: `uls = 0; t = 0;` split either way, colour locals in a block, the address-taken local moved
into the block, `n = chunks - 1` bound (2048), a separate last-chunk `last` (205), `rows * 4` in a new local (3798),
`t += nrows` (2390), `y4 += dy` before `t =` (145), `x4` hoisted (605), `i <= chunks - 2` (935), `i = 1; i < chunks`
(730), `if (chunks > 1)` wrapper (583), `if (chunks - 1 > 0)` (185), `while` (25), `do`/`while` behind an `if` (31),
`chunks - 1 > i` (25), alpha clamp on an `s16 a` (590), clamps after the if/else (4498), an empty `if (t < h)` (25),
and every `s32` local retyped `u32`, `int`, `s16` or `u16` (25 or worse).

What is controlled evidence and what is one function:

The slot-from-USE mechanism is read from the dumps of this one function (pseudo 678, insn 1805 in `.combine` to
`.greg`). Which extra pseudo the target had is not known.
