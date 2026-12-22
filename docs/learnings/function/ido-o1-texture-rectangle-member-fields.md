---
title: IDO -O1 texture rectangle: corner words in the macro's order with member reads
kind: function
compiler: ido-5.3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 145-instruction N64 sprite draw routine: a texture tile loaded with the SDK's load macro, then one texture rectangle, ten
display-list packets in all. IDO 5.3 `-O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul`, no profile change. The saved
best stood at 615 through eight or more sessions with every packet right but the rectangle (opcode 0xE4), and register rows
from there to the end. The target loads `lh x; lbu w; lh y; lbu h`; ours loaded both halfwords first.

The source change, and the measured result before and after (scores, the judge used):

The whole function written from the SDK macros was exact on its first compile (`fast_judge.py`, then the app's
`compile_and_diff`): `#define PKT(a, b) { Packet *_g = gfx++; _g->w0 = (a); _g->w1 = (b); }` on a `register` cursor, each word
in `_SHIFTL` form in the macro's own field order, and the parameter a record (`s16 x, y; ... u8 w, h`).

Reduced afterwards to the edits the 615 source needed, each measured from it:

| Edit | Alone | On the ones above |
| --- | --- | --- |
| 1. word 0 as `(0xE4000000 \| (X & 0xFFF) << 12) \| (Y & 0xFFF)`, not `(0xE4000000 \| Y) \| (X << 6) << ((0, 6))`, its four reads record members | 95 | 95 |
| 2. word 1's `x` and `y` reads as record members | 625 | 55 |
| 3. a search's comma pin `((0, (T *) (g + 0)))->v = K;` as `((T *) (g + 0))->v = K;` | 645 | 0 |

- **A raw read and a member read of the same address are different operands to IDO at -O1.** In `x + w`, `x` read as
  `*(s16 *) p` and `w` as `p[0x14]` gave both halfwords loaded first; `((struct { s16 v; } *) p)->v` and
  `((struct { u8 v; } *) (p + 0x14))->v` gave the target's order. A one-member record at the address does it as well as the
  full record, so the declared layout doesn't matter, only that the read is a member.
- decomp-repair has the three as one child, rule `texture_rect_member_fields` (615 -> 0), and edit 3 as a second site of
  `zero_comma_global_drop` (55 -> 0).

Failed experiments that would otherwise be repeated:

- Edit 1's order without the members: 960. The members without its order: 615. This is why sessions that tried the single
  `<< 12` (780, 785) dropped it.
- Members for only the halfwords, or only the bytes, of word 0 (with edit 3 in place): 935, the same as neither.
- `(u32)` casts on the fields, `((s16 *) p)[1]` or `*(s16 *) (p + 2)` for the search's nested casts: no change (960).
- Every read of the function as a member, the other packets' words left as `Y | X`: 1155; with edit 1, 470. Those words want
  the macro's order too once their reads are members.
- Each packet on one source line, and the search's `do { } while (0)` around the last packets: no change either way.

What is controlled evidence and what is one function:

The edits were judged one change at a time on this function with one profile. Why the reads order differently (how the
front end marks a member operand) is a hypothesis; it agrees with `ido-o1-switch-on-masked-field-and-first-member-bit-test.md`,
where one `and`'s operands exchanged the same way.
