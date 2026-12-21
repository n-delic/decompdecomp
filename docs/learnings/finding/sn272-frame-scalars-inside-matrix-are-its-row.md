---
title: m2c frame scalars inside a frame matrix are its translation row (SN GCC 2.7.2)
kind: finding
compiler: sn-n64-272-0006 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

An N64 game's 109-instruction matrix and display-list builder (`sn-n64-272-0006 -G0 -mips3 -O2 -mgas -meb -mhard-float`):
it fills a 4x4 float matrix at `0x10($sp)` with `guRotateRPYF`, then stores three globals at `0x40`, `0x44` and `0x48($sp)`,
then scales into a second matrix at `0x50($sp)`. m2c declared the stores as three scalars `f32 sp40, sp44, sp48;` beside
`s32 sp10[16]`, although their offsets lie inside it (0x40 = 0x10 + 12 * 4): they are the matrix's translation row.

The source change, and the measured result before and after (scores, the judge used):

Declared as scalars they take their own frame homes: frame 0xB0 where the target's is 0xA0, and every slot above moves
(the app's judge: 1110, 12 stack rows plus the rows that follow). Written as `float rot[4][4]; ... rot[3][0] = D_...;
rot[3][1] = ...; rot[3][2] = ...;` (or `f32 sp10[16]` with `sp10[12..14]`) the frame is 0xA0 and the function is exact.
Unlike IDO 5.3 at `-O1` (the `frame_scalar_aggregate_member` repair's case, which needs a named-member struct view),
GCC 2.7.2 stores a constant element of a frame array straight off `$sp` (`swc1 $f0, 0x40($sp)`), so a plain index works.

Failed experiments that would otherwise be repeated:

The saved best kept the scalars and tuned the display-list code with fences and byte casts around them (2380 under
`-0004`, 2350 under `-0006`); none of that touches the frame size. Under `-0004` the exact source scores 1035.

What is controlled evidence and what is one function:

One function, exact in the app (compiler trial applied for this function only). The frame arithmetic is general:
any m2c `spYY` scalar with `XX <= YY < XX + size` of a frame array `spXX` is that array's element. Queued as an
extension of `frame_scalar_aggregate_member` to plain array aggregates (repair request 1797886603-3aa2).
