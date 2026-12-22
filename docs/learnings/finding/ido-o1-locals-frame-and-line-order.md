---
title: IDO -O1: locals' stack order, unused bottom words, one-line statements and hand-written leaf assembly
kind: finding
compiler: IDO 5.3 / 7.1 -g3 -O1 -mips1
evidence: controlled
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

Eight functions of one N64 racing game's code segments (102 to 764 instructions: a matrix-to-fixed-point leaf, menu
handlers, a sprite-list builder, a colour/float interpolation step), all `-g3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm
-Wab,-r4300_mul -woff 649,838,712`. Six were exact under IDO 5.3 and only two under 7.1 with the same C: when typed C
leaves only register-number and `move` differences under 7.1, judge it under 5.3 before changing the source (each was
applied as a per-function profile from an exact `compiler_experiments` trial).

The source change, and the measured result before and after (scores, the judge used):

- Frame layout: IDO -O1 gives locals stack slots top-down in declaration order (first declared = highest address).
  Declaring locals in the order of the target's offsets fixed every `s` row at once. Unused declared locals keep their
  slots, so a gap in the target's layout is an unused local, and missing bytes at the BOTTOM of the frame are unused
  words declared after the last local: a 764-instruction interpolation step went 114 -> 0 by adding two unused 4-byte
  locals after the last declaration (the same words declared first: 70; after the first local: 58). The library's
  `unused_frame_padding` only pads the top and `inferred_frame_reservation` offered no child (queued as a Rust repair).
- `register` locals: in a 755-instruction sprite builder, two `register s32` locals declared first among the locals
  (before the stack locals) took `$s0`/`$s1` and fixed the frame size and 66 stack rows (5506 -> 4545).
- With `-g3`, statements on one line may interleave; on separate lines they may not. Joining a three-statement line
  start (`sp44 = ...; spB4 = ...; spA0 = &D[n];`) took the builder 4335 -> 2230, and later putting the last statement
  back on its own line was the final step (60 -> 0, `packed_body_layout` finds it).
- Pointer sums: `D + n + 12` against `12 + D + n` / `D + 12 + n` for a typed matrix pointer (`&D[n + 12]`): 510 -> 155
  under 5.3. The library's `sum_constant_before_scaled_index` now has a site for a plain index (decomp-repair #4394).
- A literal chain through base-register members, `a.w = b.w = c.w = K;`, reloads each value from memory at -O1;
  three statements in the chain's store order keep the literal in one temporary (1227 -> 0; new rule
  `literal_store_triple_chain_split`, decomp-repair #4384). A same-line macro `SET(r, v) (r).c[2] = (v); (r).c[0] =
  (r).c[1] = (r).c[2]` was exact where the expanded lines were 240 (`ido_same_line_block_collapse` finds it).
- A `switch` on an `s16` member compiled to the target's `lhu` jump index only through a `*(u16 *) &p->field` view.

Failed experiments that would otherwise be repeated:

- A 102-instruction float-matrix-to-fixed-point leaf that reuses `$t` registers in place, keeps `$at` across two `and`s
  and stores argument homes it never reads was never C: -O2 -mips1 got closest (11120), every -O1/-g3 profile was worse
  (11230 to 12905). A `.s` with the `trunc.w.s` sequences, assembled by ido-7.1 `cc -O2 -mips1`, reproduced all 102
  instructions, and it was set aside as hand-written assembly.
- In the sprite builder, every spelling of `key ^= 0x4000000` (`^=`, `= key ^`, `1 << 26`, `U` suffix, `u32` key) was the
  same 7.1 code with an extra `move`; only the IDO 5.3 profile removed it.

What is controlled evidence and what is one function:

The pointer-sum and literal-chain rules were each checked by `prove_chain` from the source before the step (the child
reaches the recorded score) and do not fire on the other functions here. The frame-order and register-local
observations hold across the eight functions of this game; the bottom-padding step is one function.
