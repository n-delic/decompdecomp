---
title: A texture rectangle's packets as macro blocks, with the conversions and pointer copies as entry locals (IDO -O2)
kind: function
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
---

A 338-instruction N64 display-list builder: a pipe sync, a primitive colour, a display list from a call, the seven
packets of a texture load, a texture scale and a texture rectangle. The project's profile was `-O1 -mips1`, where the
saved best sat at 23275; `beql`, filled delay slots and pointers kept in registers say `-O2 -mips2`, and the app applied
that profile for this function with the match.

The source change, each step scored by the isolated judge under that profile and the last one confirmed by the app (0):

| Step | Score |
|---|---|
| Rewritten from the target's words: every packet `{ T *_g = p++; _g->w0 = ..; _g->w1 = ..; }` with `_SHIFTL` | 1554 |
| `(u16)` on each float to integer conversion and on the texture line (the extra `move $t8, $t7` after them) | 162 |
| Those conversions and the texel count computed into six `u16` locals at the top | 48 |
| The `void *`-like texture parameter read through a local copy (`q = arg2;`) | 25 |
| The list parameter copied too (`list = arg0;`, `*list = p;`): the frame's last word | 0 |

- The saved source was another program: it stored two packets' words over each other (`p->hi` written twice before a
  `p++`), and its stores followed the scheduler's order. The packet words in the target name the SDK macros.
- The same program with `p->w0 = ..; p->w1 = ..; p++;` in place of the block scores 11487. The target's
  `move $a2, $v1; addiu $v1, $v1, 8` per packet is the macro's own pointer.
- The `u16` locals add no instruction where they are set: uopt forwards each expression to its use. They change which
  values win a tie for a register. Scored one after the other they go 112, 122, 122, 112, 112 from 162, so a search that
  takes one step at a time stops; with the texel count as the sixth, 48.
- `move` after an unsigned conversion's `ctc1` is the narrow cast: `(u32)` and `(s32)` casts leave no trace, `(u16)`
  leaves the move without an `andi` when the packet's own 12-bit mask follows.

Failed experiments that would otherwise be repeated:

- Unused pads for the 16 missing frame bytes fix the frame (162 -> 135) and no register.
- The packet pointer declared at other depths or beside other block locals, `do { } while (0)` around the packets, the
  shifts and masks respelled: the same registers every time.
- A local for the byte read twice (`mask = tex->mask`), at any width and place: 650 and above. It is the pointer that is
  the local, not the byte.
- Corner locals (`xh = (arg7 + w) * 4`): 400 and above.

One function; that uopt breaks the tie by the order in which it meets the values is a hypothesis from these scores.

decomp-repair (PR 4541): `packet_step_after_stores_block_copy` (11487 -> 60 in one child) and
`packet_conversion_entry_u16_locals` (172 -> 48), then the library's `entry_parameter_copy` (25, 2). Its last 2 is the
copies' place among the declarations, a request on the repair list: declared after the other locals they give 0.
