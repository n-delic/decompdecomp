---
title: IDO counter step written inside its test, and frame gaps filled by out-parameter pairs and a named call result
kind: function
compiler: IDO 7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-07
---

What the function (or case) looked like and the exact compiler and flags:

Two neighbouring N64 object updaters (64 and 107 instructions) built a matrix, spawned an effect and stepped a frame
counter, under IDO 7.1 `-O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712` (the functions' own
profile; no profile change was needed).

The source change, and the measured result before and after (scores, the judge used):

1. The 64-instruction one (20 -> 0, the app's judge): m2c's
   `t = *(s32 *)(p + 0xF8); t = t + 1; *(s32 *)(p + 0xF8) = t; if (t > 0)` kept the loaded and the stepped value in
   one register (`lw $v0; addiu $v0,$v0,1`); the target has two (`lw $t8; addiu $t9,$t8,1`). `if (++*(s32 *)(p + 0xF8)
   > 0)` matched, and so did `*(s32 *)(p + 0xF8) += 1; if (*(s32 *)(p + 0xF8) > 0)`. `t = *(...) + 1; *(...) = t;
   if (t > 0)` stayed at 20. The decomp-repair family `load_step_store_test` writes both matching forms.
2. The 107-instruction one (42 -> 0): the saved best carried four `__repair_unused_frame` fillers and a
   `__repair_home2` pointer to keep the 0xA8 frame. Rewritten from the target's frame instead: `f32 mtx[16]` at 0x68
   (the call's translation row saved as `mtx[12..14]`), the call result `obj` at 0x64, three out-parameters of one
   call as two-word arrays (`s32 a[2]; f32 b[2]; f32 c[2];`, 0x5C/0x54/0x4C, each leaving the word above it unused),
   the test call's result held in a named local `hit` (the 0x48 slot: every declared local costs a slot even when it
   lives in a register), and the saved translation in three scalars `x, y, z` declared in that order (0x44, 0x40,
   0x3C). The two `add.s` rows whose loads came field-first closed once the addend was the array element
   (`field + b[0]`): with a scalar out-parameter, neither operand order changed the load order.

Failed experiments that would otherwise be repeated:

- The 107-instruction function with scalar out-parameters: both `field + local` and `local + field` load the field
  first (42, the earlier agent's note says the same).
- `f32 pos[3]` for the saved translation: the array sits at the low end of its slot group and in ascending order,
  where the target stores the first value highest (213 / 35).
- `f32 c[3]` for the last out-parameter instead of the `hit` local: the frame size is right but the array starts at
  0x48 (2).

What is controlled evidence and what is one function:

Both are single functions judged by the app (verified). The step-in-test fold is controlled: undoing it in the matched
source returns the 20-point register rows, and the new family's child of that undone source scores 0.
