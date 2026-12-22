---
title: an IDO -O1 scaled texture-tile drawer (1836 instructions), exact at the second compile from its matched sibling, and from its saved best in seven library steps
kind: function
compiler: ido-5.3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
---

What the function looked like: the scaled twin of the drawer in `ido-o1-tile-image-drawer-from-packets-and-draft.md` (fifteen parameters,
an image loaded strip by strip, 84 two-word packets through a pointer to the display-list cursor). Its saved best (33454 in the isolated
judge) was a much-permuted program; no profile change was needed.

**By hand.** The sibling's C (one `{ Packet *g = (*gfx)++; g->w0 = A; g->w1 = B; }` a packet), with the two scaled sizes computed
after the image's fields (their results are never read, and -O1 keeps them) and the last packet's scale from the parameters: 300 at the
first compile. The one row left was `lw $t0, 0x15c($sp)` where the target has `move $t0, $t3`: the first `switch` reads the register
the comparison just before it loaded.

| the test on the two sizes, `w` and `h` | score |
|---|---|
| `if ((w > 0) && (h > 0)) { BODY }` | 300 |
| the two tests nested, or everything in one `&&` with commas | 300 |
| `if ((w <= 0) \|\| (h <= 0)) { return; } BODY` | 0 |

The unscaled sibling matches with the `&&` form and has the same `move`; the divisions between the loads and the test are the visible
difference. Why ugen forgets the register here is not known (IDO has no source): try the guard whenever this row is the only one left.

**From the saved best**, each scored on top of the ones above:

| step | score |
|---|---|
| the cursor stepped by 8 bytes at every packet (`m2c_pointee_cursor_byte_step`, extended) | 21564 |
| `(x - 1) * 4` as `(x - 1) << 2` (`incremented_operand_scale_shift`) | 11309 |
| a nested `==` ladder whose arms all `goto` one join, as a `switch` in the target's arm order (`equality_ladder_goto_four_case_switch`) | 8617 |
| 84 packets, each with a pointer declared in its own block, the outer declarations dropped (`pointee_packet_own_block_pointer`) | 6675 |
| `((u8) r << 24)` as `((r & 0xFF) << 24)`, like the word's other channels (`byte_cast_channel_shift_mask`) | 1600 |
| `(n + (a - b)) - 1` as `((a - b) + n) - 1` at one site (`difference_before_addend_less_one`) | 300 |
| the guard (`ido_guard_prefix_return`) | 0 |

- **From m2c's untouched draft** the rules before this change were already enough: 41501 -> 29221 -> 9972 -> 307 -> 300 -> 0
  (`m2c_pointee_cursor_byte_step`, `m2c_slot_copy_temp_fold`, `incremented_operand_scale_shift`, `compare_sides_locals`,
  `ido_guard_prefix_return`). A draft that scores worse than a long-searched best can still be the shorter way.
- A block's own pointer takes its frame word downward in source order at -O1, so packets need no `spXX` names and no declaration order.
  Renaming the pointers by hand to the target's `spXX` homes gives the same 0.
- The rules are in decomp-repair #4643. The match relies on no scaffolding; the two scaled sizes are computed and never read, as in
  the target.
