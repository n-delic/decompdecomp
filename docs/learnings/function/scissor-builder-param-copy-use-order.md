---
title: scissor builder param copy use order
kind: function
compiler: SN GCC 2.7.2 (0001) -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-07
---

What the function (or case) looked like and the exact compiler and flags:

A 92-instruction N64 leaf (SN GCC 2.7.2 build 0001, `-G0 -mips3 -O1 -mgas -meb -mhard-float`) that rejects an
off-screen rectangle, clamps four `s16` coordinates to 0..320/0..240 and appends `gDPPipeSync` and `gDPSetScissor`.
The float pool word it multiplies by is the `4.0F` of the gbi.h scissor macro, and the `-(x > 0) & x` clamp m2c wrote
is GCC's form of `if (x <= 0) x = 0;`.

The source change, and the measured result before and after (scores, the judge used):

- m2c draft with `D_800CDF08[0]` and m2c's clamps: 6185 (app judge).
- gbi macros written out (`_SHIFTL(...((float)(x) * 4.0F)...)`), `if (x <= 0) x = 0;`: 55.
- the two command pointers as two locals (`gfx`, `gfx2`) through `cur = &gfxCursor`: 10, only the `$a1`/`$a2`
  parameter moves swapped.
- `s32` parameters copied into `s16 x, w, y, h` locals in the order the body first reads them (the reject test reads
  x, w, then y, h): 0. The prologue moves follow the order of those copies.
- decomp-repair family `narrow_parameters_use_order_copy` (RetroReversing/decomp-repair#2809) emits that child from
  the 10 source; `prove_chain --families all` found nothing from 10 before it.

A second function the same session: a 77-instruction switch of nine `appendTextString` calls was exact as a plain
`switch` with `break`s under KMC GCC 2.7.2 `-O0 -g` (its neighbours' profile), applied with `compiler_experiments` +
`suggest`.

A third, open: a 156-instruction projection/look-at setup saves `$f20` with `sdc1`, which only the
`sn-n64-272-0001-as0004` pairing (0004's assembler) writes; 2955 -> 2355 with that profile alone.

Failed experiments that would otherwise be repeated:

- `x &= -(x > 0)` (m2c's spelling): GCC writes `sra/nor` (1205); `x = x > 0 ? x : 0`: 1205.
- K&R parameter declarations in another order: 10 (declaration order does not move the copies).

What is controlled evidence and what is one function:

One function each; the parameter copy order rule matches `param_copy_order_narrow`'s note on `assign_parms`.
