---
title: Dead index zero, display-list CMD chain, disjunction and per-arm tail calls on a 2,433-instruction menu renderer
kind: function
compiler: SN GCC 2.8.1 (sn-n64-281) -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: observation
date: 2026-12-02
---

What the function (or case) looked like and the exact compiler and flags:

An N64 menu/state renderer of 2,433 instructions, built with SN GCC 2.8.1 (`-G0 -mips3 -O2 ... -mfp64`; it scores 20 less
under `-mfp32` because it only uses even float registers). It is a long chain of `if (flag == 1) { draw text; return; }`
blocks, a credits-row counting loop and one six-command display list.

The source change, and the measured result before and after (scores, the judge used):

The app's standalone judge (`fast_judge.py`) was used and every score was confirmed with `compile_and_diff`:
- 6000 -> 5731: the target zeroes `$s3` right after the entry code and never reads it again (it is also saved and restored).
  It is a top-level `s32 i = 0;` that is used only as the index of the pointer walk
  `while (strCompare(p + i * 0x48, end)) { i++; ... }`. Loop strength reduction removes `i` but keeps its zeroing at entry.
  Library family: `dead_index_walk_local`.
- 5731 -> 4076: m2c's display-list chain (`first = gDisplayListPtr`, `+ 8` temporaries, `M2C_FIELD` word stores,
  cursor written back between them) written as six `CMD(gDisplayListPtr++, w0, w1);` over `GfxCmd *gDisplayListPtr`.
  Library family: `m2c_gbi_chain_cmd`.
- 4076 -> 3541: `if (a == 0) { if (b == 0) T else E } else E` written as `if (a != 0 || b != 0) E else T`. This gives the
  target's `beql`. Library family: `nested_else_disjunction`.
- 3541 -> 2421: a call after an if/else written at the end of both arms. Both arms already ended with a call to the same
  function, and cross-jumping merged the tails back into one copy, so the arguments keep the arms' `$s0`/`$s1`.
  Library family: `trailing_call_into_arms`.
- 2421 -> 2401: `extern void *D_800FA198[]` indexed directly. This fixes the order of the array's `lui` and the index's `lui`.

Failed experiments that would otherwise be repeated:

These are about the remaining rows. In five blocks shaped `if (X == 1) { if (D == 0) { f(3); D = 1; } body }`, the target
computes the body's constant `1` and `&local` again after the inner `if` joins. It uses a fresh `li $s0, 1`, `D_800727FC +=`
becomes `addu $s0`, and a global's `%hi` is computed again for its store. Ours carries the compare's `1` register (`$s2`)
and the `%hi` (an extra saved `$s4`) across the join. None of these changed a single row:
- `u32` externs;
- `do {} while (0)` around or inside the inner if, or an unused user label inside it;
- a `switch` with one case;
- else-goto;
- a static inline helper;
- a block-local `one` (set before the if, in the then-block, or both);
- the whole body duplicated in both arms;
- seven extra tests before the chain (checked against the PATHLENGTH theory);
- nested `&&`;
- `return` in place of the else.
`-fno-cse-skip-blocks`, `-fno-cse-follow-jumps`, `-fno-rerun-cse-after-loop`, `-fno-expensive-optimizations` and
`-fno-schedule-insns` are all much worse.

What is controlled evidence and what is one function:

One function. Each library family reproduces its step byte-for-byte from the source before it.
