---
title: camera set-up written from its matched callees' types, corner sums in u16 locals and offsets shifted
kind: function
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-23
---

A 689-instruction camera set-up of an N64 racing game: it copies a viewport record, writes a run of display-list packets
(viewport, scissor, fog, combiner), builds a projection and two look-at matrices, scales the 3x3 part of one, then draws
two node lists. Its saved best was an m2c draft at 38779 after several sessions of repairs.

Measured with the app's judge:

| step | score |
| :-- | --: |
| m2c draft | 38779 |
| rewritten from the target with the records its two matched callees declare (node, display-list cursor, dynamic buffer) | 2554 |
| offsets `extern u16`, the `&&` as two nested `if`s, the float matrix local inside the block that uses it | 845 |
| viewport translations `(x + ofs) << 2` instead of `* 4` | 15 |
| `((s16) r->x + ofs) << 2` instead of `(s32)` | 0 |

What decided the rows, each measured by undoing it alone in the exact source:

- Scissor corners `rect->x0 + ofs` in `u16` locals set before the packets (`andi 0xffff; mtc1; cvt.s.w` at each use). Summed
  in the packet: 10075.
- A float truncated, offset by a `u16` and multiplied by 4 into a halfword: `* 4` is computed in a word from a zero-extended
  copy of the offset (one more register, an extra `andi`), `<< 2` is narrowed to the store's width. The `(s16)`
  cast keeps `trunc.w.s; mfc1`'s register the first operand of the `addu`. Shift alone 15, cast alone 1610.
- `if (a != 0) { if (b == 0) {..} }` against `if (a != 0 && b == 0)`: 1167.
- A `u16` whose address is passed got the slot below the matrix because the matrix is declared in a later inner block;
  at function level its slot comes first (382).
- The rows of the 4x4 matrix scaled with two `for` loops; m2c's goto loop over two pointers 210 (510 as drafted: it steps
  an `f32 *` by the target's byte counts). On an extern that is not declared as the matrix, the element must be a record
  member, `((Rec *) &M)->m[i][j]` (0): through a `(f32 (*)[4])` cast the scale is read again each pass (725).

The packets did not matter once grouped: `*cursor++` a packet and one base with `cursor = base + k` compile alike. In the
draft's scheduled order (stores of different packets mixed) they cost 4670.

decomp-repair rules `scissor_corner_sums_u16_locals`, `truncated_float_offset_quarter_pixels` and
`matrix_rows_goto_scale_nested_for` carry three of the steps.
