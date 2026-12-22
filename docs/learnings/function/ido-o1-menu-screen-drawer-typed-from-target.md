---
title: an IDO -O1 menu screen drawer (3939 instructions), 102682 to 15368 at the first compile of a typed rewrite, then five rules to 0
kind: function
compiler: ido-5.3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
---

What the function looked like: one screen's per-frame update and drawing. It fades a level, walks an array of 0x38-byte menu items
(text, position, colour, font, flags, callback, data), draws each by its flags, then handles the pad. The saved best (102682 in the
isolated judge) was a searched m2c draft: a byte pointer with casts, every `spXX` at function scope, `goto` loops. Eight earlier claims
released it as too large. No profile change was needed.

**What worked: write it once, typed, from the whole target.** The best's control flow was right, so it served as the outline; every
expression and type came from the assembly. At -O1 each statement is compiled on its own, so size is no obstacle: a wrong statement
costs its own rows and the register round after it. Written that way at the start:

- the item array as a record, `items[i].flags`, with `items` and `i` as `register` locals (`$s0`, `$s1`) and the last loop's counter (`$s2`);
- each drawing case's locals in descending order of the target's stack homes (`x, y, a, pick` for `0xB0, 0xAC, 0xA8, 0xA4`), so the list of
  `sw` homes gives every declaration's place; a home nobody uses is an unused local;
- plain `for (j = 3; j >= 0; j--)`, a `switch` on a byte member, early `return`s that all jump to the epilogue.

That judged 15368 at the first compile. The rest, from there, each a library rule on top of the ones above:

| what the rows showed | the C | score |
|---|---|---|
| `lui; addiu; lw 0x24($t)` where ours has `lw %lo(D+0x24)($t)` | a record global read as an array's first element, `D[0].m` (`ido_record_global_zero_element`) | 11705 |
| `andi $s4, $v0, 0xFF` where ours has `move $s3, $v0; andi`, and a frame 8 bytes too small | the callee returns `u8`, no cast (`masked_call_argument_u16_return`, now also for bytes) | 8436 |
| the two bytes of `x[0], x[1]` loaded in the opposite order | `(x[0] << 8) \| x[1]`, not `x[1] \| (x[0] << 8)` (`byte_pair_high_byte_first`) | 5187 |
| a pointer and its field loaded again after a test that had just loaded them | `if (p->n != 0) { WORK } else { return; }`, not `if (p->n == 0) { return; } WORK` (`ido_guard_void_return_else_arm`) | 2552 |
| `$tN` one round off from a loop's end on | `for (..; j++, x += 18)`, not `x += 18;` last in the body (`counted_for_cursor_step_to_header`) | 0 |

- **What did not matter.** Hoisting every block's locals to the function's top in the same order: still 0. The item array as a byte pointer
  with casts, `*(s32 *) ((s8 *) (items + i * 0x38) + 0x1C)`: 520, registers only. Both count-down loops in m2c's shape
  (`t = j - 1; j = t; .. while (t >= 0)`): 8600, from the extra stack words.
- A frame that is 8 too small is not always a missing local. Here it was a second saved register (`$s4`): a call result narrowed to a
  byte is kept in another register than a word result.
- **The guard goes the other way from another drawer's.** `ido-o1-scaled-tile-drawer-guard-return-and-packet-blocks.md` needs the leaving
  guard (`ido_guard_prefix_return`), this one the else. The rows tell: when the target reuses the registers the test loaded, the work is the test's own arm; when it loads
  them again, a `return` came between. `if (C) { return; } else { WORK }` is the guard's code (3655, unchanged).
- **The saved best was closer than it looked.** Its `u8 *temp_s0`, the array nearly every access goes through, was not `register`: with
  that alone 102682 -> 73449, with the two counters as well 45523. `m2c_saved_register_webs_register_locals` skipped it because it knew only
  `void *` and `s32 *` (now any pointer). Five more library steps reach 33472, and seven clean-up edits by hand 29871. The rewrite was shorter.
- The rules are in decomp-repair #4654 and #4667. The match has one unused local (a hole in the frame at `0x64`) and reads its six pooled
  float constants through `extern`s, as the saved best did; no other scaffolding.
