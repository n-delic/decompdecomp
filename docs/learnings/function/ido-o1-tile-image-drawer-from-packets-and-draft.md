---
title: an IDO -O1 whole-image texture-tile drawer (1786 instructions), exact at the first compile from one packet macro, and from m2c's draft in five library steps
kind: function
compiler: ido-5.3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
---

What the function looked like: an N64 drawer that takes a pointer to the display-list cursor (`s32 **arg0`), an image (width, height,
format, then the pixels), a palette, a place and a colour, and loads the image strip by strip: a `switch` on the format in each arm of a
loop over the rows left, seven packets a case, 89 words of frame. The saved best (133719) was a wrong program whose `switch` had lost
its case labels; a draft kept under `-O1 -mips1` stood at 41179. The clipped version of the same drawer beside it was already
matched and gave the shape.

**By hand.** One typed rewrite, exact at the first compile: `Packet { s32 w0; s32 w1; }`, an `Image` record, the five named locals in
descending `spXX` order, and every command as `{ Packet *g = (*gfx)++; g->w0 = A; g->w1 = B; }` on one line. The 84 packet
pointers need no names: IDO -O1 gives each block's `g` its own frame word, downward in source order, which is the target's
`0x150($sp)` .. `0x4($sp)`. The words follow the SDK's tile macros with plain arithmetic (`(w - 1) << 2`).

**From m2c's draft**, each scored on top of the ones above:

| step | score |
|---|---|
| the draft (`s32 **arg0`, `*arg0 += 8`) | 41269 |
| the cursor stepped by 8 bytes, `*arg0 = (s32 *) ((s8 *) *arg0 + 8)` or `*arg0 += 2`, the same code (`m2c_pointee_cursor_byte_step`) | 28999 |
| `temp = E; spN = temp; .. temp ..` as `spN` alone, 31 declarations dropped (`m2c_slot_copy_temp_fold`) | 19881 |
| the second word m2c shares through `var_t2 = sp150; goto block_16;` stored in each arm (`m2c_shared_pointer_store_goto_arms`) | 9812 |
| `(x - 1) * 4` as `(x - 1) << 2`, 32 times (`incremented_operand_scale_shift`) | 7 |
| `if (left > rows)` for `if (rows < left)` (`compare_sides_locals`) | 0 |

- IDO -O1 distributes a product over a constant (`sll 2; addiu -4`) and keeps a shift as written (`addiu -1; sll 2`), for `- 1` as for
  `+ 1`.
- A frame far too large in an m2c draft is its `temp_*` locals: each takes a home. Count them against the difference first.
- The library before these rules, given 250 judged children from the draft, reached 34127 through `m2c_value_temporaries_readback`;
  after the cursor step that family has no improving child.
- The match relies on no scaffolding and changed no profile.
