---
title: an IDO -O1 board window scan, registers and pointer declared above the arrays, the cell's step in the for header
kind: function
compiler: ido-5.3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
---

What the function looked like: a 150-instruction N64 leaf that scans a 4x4 window of a 10-wide board of 3-byte cells
(type, colour, piece id), counting the cells of each piece in two small stack arrays. The saved best held 1040: every
opcode right but one inserted and one deleted, the frame 8 bytes too large (0x20 for 0x18), register rows all over.

Four edits, each scored by the exact judge alone and together (start 1040):

| edits | score |
|---|---|
| frame: six `register u8` locals, then the pointer, then the arrays, then the two byte flags; no pad, no `register s32` | 420 |
| record: the `u8 *` cell pointer typed as a 3-byte record, named members | 1080 |
| postinc: `a[n] = 1; ..; n++;` as `a[n++] = 1;` | 795 |
| step: the cell pointer's step in the inner `for` header, `x++, p++` | 1025 |
| frame + record | 440 |
| frame + postinc | 180 |
| frame + record + postinc | 25 |
| frame + postinc + step | 165 |
| all four | 0 |

What each decides at -O1:

- Homes follow declaration order from the top of the frame, one byte for a `register u8`; the target's hole at
  0x10..0x11 below the parameters is the six byte homes' alignment, not a pad.
- `beq $t4, $t8` for `v != p->colour`: with a subscript (`p[1]`), `*(p + 1)`, or either operand order the temporary is
  first (`beq $t8, $t4`); a named member keeps the written order.
- The order `x++, p++` in the header matters: `p++, x++` gives the same 25 as `p++;` as the body's last statement.
- The pointer's start stays a byte sum, `(Cell *)((u8 *)G + (x + y * 10) * 3)`; `&G[x + y * 10]` adds the scaled index
  first and turns the temporaries of the whole function.
- `sp[i] != p->id` with `continue`, or `==` around the two statements, compile alike.

The library reached 33 from the same 1040 by itself (`ido_sp_declaration_order`, `typed_member_slide`,
`equality_load_swap`, `scalar_slot_swap`, `ido_sp_declaration_order`; `prove_chain.py --max-judged 2500`, the default
cap of 400 stops at 68). The remaining three steps are decomp-repair rules now: `ido_unread_pad_word_byte_register`
(33 -> 30, either half alone 658), `counted_for_cursor_step_to_header` (30 -> 5), `byte_compare_member_read` (5 -> 0).

One function; the edit table is controlled, the reasons given for IDO's choices are hypotheses (no compiler source).
