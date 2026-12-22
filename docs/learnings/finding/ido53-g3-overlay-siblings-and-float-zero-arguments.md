---
title: IDO 5.3 -g3 menu overlay: siblings with other globals match by renaming, and addiu $aN,$zero,0 is a float 0.0f argument
kind: finding
compiler: ido-5.3 -g3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

- Eight functions of an N64 racing game's menu overlay and save code (195-754 instructions), all saved on the
  project default `ido-7.1 -O2 -mips2` with bests of 19500-75400 (m2c drafts, a small model's drafts). Every target
  has a `nop` after loads (`-mips1`), reloads the state pointer from its stack home before each statement and keeps
  statement order (`-g3 -O1`); the compiler map names `ido-5.3 -g3 -O1 -mips1` for that part of the game.
- Five had a matched sibling (find_similar 70-94%) whose instruction stream is the same except relocation targets,
  immediates and float constants: a slide-in updater, a fade with a `switch` on a mode byte, a colour ramp that
  writes `c[0] = c[1] = c[2] = v` into rows of a 0x2C-byte HUD record table, and the other three were written fresh
  from the target (a digit splitter, a save-block loader, and the save-block writer, the loader's mirror).

The source change, and the measured result before and after (scores, the judge used):

- The sibling's C, its data externs renamed to this function's targets (`extern u8 D_8017CA84[]` for a relocation to
  `func_8017C50C+0x578`: data the splitter filed inside a function symbol), its constants replaced, judged with
  `fast_judge.py --toolchain ido-5.3 --replace-flags='-g3 -O1 -mips1 ...'`: 0 at the first or second judge for each,
  then a `compiler_experiments` trial (exact) applied with `suggest`. `ido-7.1` with the same flags is also exact; the
  map's `ido-5.3` was applied.
- A row index computed as `negu` then the stride (`(-i) * 0x2C + base` with the member offset `0x64` in the load) is
  `rows[2 - i].f` (the constant row folds into the offset); exact.
- The chained grey store needs the sibling's order, `c[0] = c[1] = c[2] = v` (the target stores `c[2]` first); the
  reverse order gives the same instructions with the stores swapped (not exact).
- The save loader: one struct for the save block at the address of its first field (`extern SaveBlock D_8015B528`),
  record tables as `R6 x[3][5]` (6-byte, 2-aligned struct copies become `lwl/lwr/lhu` through `$at`), exact first try;
  its mirror (the writer) needed only an `s32` pad below the state pointer (frame 0x30, an unused word at 0x28).
- One call `f(1, 0, 0, -50.0f, 0.0f, 0.0f, 0.0f, 0.0f)` scored 400: the target loads `$a1`/`$a2` with
  `addiu $aN, $zero, 0`, ours with `move`. IDO writes the zero *bit pattern of a float* with `addiu` and an integer 0 with
  `or`, so those parameters are `f32` passed in integer registers (O32 after a leading `int`). Prototype
  `(s32, f32, f32, f32, ...)` and `0.0f` literals: 400 -> 0.

Failed experiments that would otherwise be repeated:

- Tuning the saved bests under `-O2 -mips2`: none were near; the profile was the whole difference.
- prove_chain with the float-argument families (`float_argument_prototype`, `float_argument_bits`,
  `float_bits_call_argument`, `native_setup_call_zeros`) on the 400 source: no child. Queued as a repair
  (`float_argument_prototype` should read `addiu $aN, $zero, 0` as f32 evidence).

What is controlled evidence and what is one function:

- The profile and the sibling renaming are eight functions in one game; the `addiu` zero tell is one call, but the
  instruction choice is IDO's for any float constant zero passed in an integer register.
