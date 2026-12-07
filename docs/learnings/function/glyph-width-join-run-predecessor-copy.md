---
title: glyph width join run predecessor copy
kind: function
compiler: sn-n64-272-0001-as0004 -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-07
---

What the function (or case) looked like and the exact compiler and flags:

A 113-instruction glyph-width lookup in an N64 racing game (SN64 GCC 2.7.2 build 0001 with the as0004 assembler,
`-G0 -mips3 -O1 -mgas -meb -mhard-float`, a per-function profile; the project default scored the saved best 755). Four
font arms each read a per-character table byte; `0xFF` means "use the font's base width plus a constant", otherwise the
table entry plus the base width. Font 0 scales both through a double division (`(s8)x * 2 / k`, then `trunc.w.d`). Every
arm ends `x << 24` and the function returns `>> 24` (an `s8` result). The m2c-shaped best kept the shared code behind
`block_24:` (second byte load and add), `block_25:` (`<< 24`) and `block_26:` (`return v >> 24`). The brief's closer
attempt under that profile scored 10: one register row (`mfc1 $v1` / `sll $v0,$v1` where the target has `$v0`) in the
second float arm.

The source change, and the measured result before and after (scores, the judge used):

Judged with the app's judge (`fast_judge.py`, then `suggest`), from the 10 source:
1. Copy every join run into every predecessor down to the return label (each `goto block_24/25` becomes the run and
   `goto block_26;`, and the final `if/else` arms each get the trailing `<< 24`): 10 -> 10 alone.
2. The second float arm's `trunc` result in an arm-private local instead of the shared `temp_v1`: 10 -> 500 alone (the
   two float arms are cross-jumped into one).
3. Both together: 0. decomp-repair `join_run_predecessor_copy` offers the copy and the copy with each
   `arm_private_rename` on top as one child.

Why, read from the SN64 2.7.2 source (`jump.c`, `local-alloc.c`, `mips.md`): `fix_truncdfsi2` clobbers a GPR scratch
that local-alloc gives the lowest free register. With the result in a global (a name several arms set), the scratch takes
`$v0` and the result must avoid it (`$v1`). With a block-local result, the result takes `$v0` and the scratch `$v1`, the
same insn as the first float arm's, so the final `jump_optimize` cross-jumps the two arms (they jump to one label and end
in identical `fix; sll`). It only compares jumps through `jump_chain`, which covers labels older than the pass: when
each arm writes its own `<< 24` and no label sits before the shared `<< 24`, the first cross-jump of each arm (one insn,
against the code before the return label) makes a new label, and the arms are never compared with each other. m2c's
`block_25:` label is that old label, so the copy is what keeps the arms apart. The table arms also had to load the
second byte into the shared `temp_v1` (as m2c's run does), or its block-local load took `$v0` and pushed the result
variable to `$v1`.

Failed experiments that would otherwise be repeated:

Under the closer profile: the arm's result written straight into the result variable (`v = (s32)(...) << 24`: 65, the
fix output is combined into the global, which conflicts with the scratch), a block-scoped `{ s32 t = ...; v = t << 24; }`
without the copy (500, cross-jumped), reusing `idx`/`temp_b`/`range_check` for the result (35-170), a `goto block_25`
from the float arm with a `var_v0_4` result (850: the copy into the global is merged by local-alloc's
`optimize_reg_copy`, fenced or not), per-arm `return v >> 24` (500), a clean rewrite with `u8` parameters and an `s8`
result (1155). `prove_chain --families all` from 10: no child improves (400 judged); `decomprepair` (the pinned release) on the 10
source: 280 children from 287 families, none below 10. The gcc-2.7.2-kmc `-O1` profile was farther (1140+).

What is controlled evidence and what is one function:

One function; each edit judged by the app's judge in order. The cross-jump and scratch-allocation reasons are read from
the compiler source and the `-da` dumps (`passes.py --save`: the `.lreg`/`.greg` fix insns and conflicts), not from a
separate micro-test.
