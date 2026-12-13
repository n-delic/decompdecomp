---
title: quad emit scaled colours hoist priority
kind: function
compiler: SN GCC 2.7.2 (sn-n64-272-0001) -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-13
---

What the function (or case) looked like and the exact compiler and flags:

A 4731-instruction quad-drawing routine of an N64 game (frame 0x240), SN GCC 2.7.2 with
`-G0 -mips3 -O2 -mgas -meb -mhard-float`: the sibling of the routine in
`quad-emit-matrix-hoist-pointer-local.md`, with three extra arguments that scale every vertex colour before
the emit (`c = c * s / 4096; if (c >= 0x100) c = 0xFF;`, `s16` colour locals). Rewritten from the sibling's
matched source (macros `XF`, `SETMTX`, `EMIT`, `PUTV`); the boundary was right. Saved best before: 434337.

The source change, and the measured result before and after (scores, the judge used):

Measured with the app's judge (`fast_judge`, then `setup.py try`), each step from the previous:

- The sibling's source plus the colour scaling, signature `(Obj *obj, s32 sr, s32 sg, s32 sb)`: 50622.
- `clut = q->c3[3] & 0x1F;` before the twelve scaling lines instead of after them: 42472.
- Locals declared per vertex (`x0, y0, z0; r0, g0, b0; u0, v0` then vertex 1, ...), `Quad *q` first: 42302.
- In the vertex-record macro, `(gg) + ((rr) * 256)` and `((bb) * 256) + (aa)` instead of `<< 8`: 2005, all
  four records of every emit at once. With the shift the halfword store let the `s16` operand's sign extension
  fold into one `sll 8`; the product keeps the target's `sll 16; sra 8`. Each site alone was worse (88060,
  37957); only all of them together paid. Now the `shifted_term_multiply` repair family (decomp-repair #3162).
- The first path's emit (its own copy of the macro): the depth sum held in a variable,
  `zs = z0 + z1 + z2 + z3; zs = zs / 16; otz = zs;` (`s32 zs` at function scope): 905 (via 1130 with
  `otz = sum; otz = otz / 16;`). The other paths keep `otz = (z0 + z1 + z2 + z3) / 16;`.

What is left at 905 (four rows, all in that path's loop): the loop hoists the matrix element addresses and
global.c gives registers to two of them; the target's are `+0x34` and `+0x20`, ours `+0x18` and `+0x34`.
From the flow dump: each hoisted address is used 3 times, so its priority is `int(30000 / live_length)`;
`+0x18` lives 612 insns (priority 49), `+0x34` 611, `+0x20` 610. The target needs `+0x18` at 613 (48), i.e.
exactly one more insn in the loop at flow time that is gone by the final code (the final code is otherwise
identical, instruction for instruction). Every source that added such an insn changed something else:

- `{ s32 t_ = tpage; D_80092E48 = t_; }` in the else arm: hoisting right, but the sign extension is shared
  with the bucket index (`sll 16; sra 16; sll 3` instead of `sll 16; sra 13`): 350, 270 with the copy one
  statement later.
- A block-local `s16` temp through one clamp (`{ s16 t_ = r0 * sr / 4096; if (t_ >= 0x100) t_ = 0xFF; r0 = t_; }`):
  hoisting right, one extra `move` in a delay slot: 310.
- The dividend variable reused in the tpage block (`n`): hoisting right, tpage registers wrong: 1175-2600.

Failed experiments that would otherwise be repeated (all 905 or worse, from the 905 source):

- Dead stores and copies of `zs` anywhere in the loop (flow deletes dead sets before counting live length, and
  cse folds a copy whose source is set by the previous insn).
- `d++; d++;`, `q += 0`, split increments (loop's givs swallow them).
- Casts `(s32)`/`(s16)` on every emit statement; `{ s32/s16/u16 t_ = E; X = t_; }` on every statement;
  delayed copies across one statement; the clamp as a ternary, `> 0xFF`, `*=`; clut spellings; the tpage
  compare spellings; GW macro shapes per call; the vertex-record spellings (`0 - (yy)`, operand order, casts);
  the transform's destination written by field or through a pointer (worse); every order of the else arm's
  five stores; `zs` declared at every position; `otz` separate and retyped (`u16` fixed the hoisting but adds
  `andi 0xffff`).
- A function-scope `nn` for the tpage block's `n` (`s32`, `u32`, `int`).

What is controlled evidence and what is one function:

One function. The `* 256` step and the dividend step were each measured alone on the same source. The
priority arithmetic is read from this compile's `-df -dg` dumps (`passes.py --save`), so it is controlled for
this source; which source construct gives the target its extra flow-time insn is not known.
