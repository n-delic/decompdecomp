---
title: IDO -O2 tiled background drawer, each composite display-list macro on one source line and one u32 channel in the colour word
kind: function
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 227-instruction N64 leaf that takes a display-list cursor, an image and four `u8` channels, sets the RDP's state (nine packets, one of
them in either arm of `if (a == 0xFF)`), covers a 320x240 screen with 64x30 tiles in two loops and returns the cursor. Its address
range's profile was `-O2 -mips3 -32`, and 147 attempts under it had stopped at 9350. The target has a `bnel` and no 64-bit
instruction, while every C compiled under `-mips3` had `dsll32`/`dsrl32` for the `u8` arguments: `-O2 -mips2`. The project's
default is `-O1 -mips1`.

The source change, and the measured result before and after (scores, the judge used):

`fast_judge.py`, then the app: 0 at the second compile. Written from the SDK macros, `{ Gfx *g = gfx++; g->w0 = ..; g->w1 = ..; }` a packet
on the parameter itself, `_SHIFTL` spelled out, `for (y = 0; y < 240; y += 30) for (x = 0; x < 320; x += 64)`:

| source | score |
|---|---|
| each packet on its own line | 1225 |
| the seven packets of `gDPLoadTextureTile` on one line | 330 |
| the three of `gSPTextureRectangle` on one line | 895 |
| both (exact) | 0 |
| both, under `-O2 -mips3 -32` | 11080 |

Every instruction was right at 1225: only stores, cursor steps and masks were in another order, since as1 schedules by source line and a
macro is one line of the game's file.

From the exact source, one change at a time:

| change | score |
|---|---|
| the line width `((((x + 63) - x + 1) * 2) + 7) >> 3` written `0x87 >> 3` or `0x10` (the target has `addiu 0x87; sra 3`) | 4037 |
| corners as `x * 4` instead of `x << 2` | 9469 |
| colour word without the `& 0xFF` masks | 2380 |
| packet members `s32` instead of `u32` | 885 |
| the last colour channel as `(a & 0xFF)`, an int, instead of `((u32) a & 0xFF)` (the other three either way) | 1830 |
| `y != 240`, `x != 320`; the order of the two counters' declarations; `s32 img` | 0 |

From m2c's draft (22268), decomp-repair #4407's rules: `m2c_texture_tile_loops` 10336, `m2c_packet_run_param_cursor` 4974,
`gbi_packet_macro_words` 1114, `m2c_masked_byte_parameters_u8` 8, `unread_stack_scalars_drop` 0. The first form of the exact source's last
step is `gbi_composite_macro_line_join` (1225 -> 0).

Failed experiments that would otherwise be repeated:

- The searched best (one local for both counters, one packet pointer, precomputed corners, fences) is no start: 8141 under the right profile,
  17737 with its fences opened.
- The two `u8` parameters m2c drafts as `s32`, narrowed one at a time: the first goes to `s8` (1100 -> 700, `u8` 810) and nothing improves on it; both
  as `u8` 8, and 0 with m2c's unread locals dropped (at `-O2` they have frame homes too).
- `m2c_packet_run_param_cursor` on the raw draft gives 17710, but it is a wrong program: it converts only some of the loop's packets. Rewrite the loops first.

What is controlled evidence and what is one function:

One function. The two tables are controlled (one change on otherwise identical source). That a composite macro is one line to as1 agrees with
docs/learnings/function/ido-o2-returned-cursor-packets-one-line.md, which has it for the two words of one packet. The seven packets of
`gDPLoadTextureBlock` should behave the same (hypothesis, not measured).
