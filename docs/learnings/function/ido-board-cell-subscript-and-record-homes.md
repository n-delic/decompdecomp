---
title: An IDO -O1 board-cell read matched as a subscript with the unscaled term first, and records declared among the register locals
kind: function
compiler: ido-5.3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: controlled
date: 2026-12-20
---

What the function (or case) looked like and the exact compiler and flags:

A 224-instruction N64 puzzle-game neighbour check (`ido-5.3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul`,
the project's own profile, unchanged): two loops over a piece's four blocks copy a 2-byte `Pos {s8 x, y}` record
out of the piece, call the board lookup for each of the four neighbours and clear or count a flag bit; then it
reads the piece's cell pointer from the board global (`D + 4 + (y * 10 + x) * 4`) twice and asks a flood check in
four directions. Eight `register` locals (`$s0..$s7`), two address-taken `Pos` locals, frame 0x60. The saved best
(164, many small-model sessions) had the target's instructions; what differed was one record's frame home (0x38
where the target has 0x50) and 31 register rows in the two cell reads and everything after them.

The source change, and the measured result before and after (scores, the judge used):

All scores are the app's judge (`fast_judge.py`; the 0 confirmed by `setup.py try`, "linked bytes verified
identical").
- The cell read, m2c's byte offset `*(void **)((char *)D + (y * 10 + x) * 4 + 4)`, written as a subscript with the
  unscaled term first: `((void **)D)[((u32)x + y * 10) + 1]` (164 -> 9 alone). The halves alone: the subscript with
  m2c's index order 134, the byte form with the reordered index 74. `10 * y + x` in the subscript was exact too;
  `x + y * 10` without the cast was not (above 65). IDO's ugen emits an address sum's operands in source-tree order and
  hands out temporaries in rotation, so the subscript puts the base first in the final `addu` (as the target) and the
  index order picks which of the two `lb` results gets the first temporary; each fix renames every later temporary.
  The matched lookup function that reads the same board writes `(unsigned long) x + y * 10`: read the matched callee
  first.
- Each `Pos` declared right after the register locals of the loop that uses it (`sp1` after the third register local,
  `sp2` after the seventh) instead of both after all eight: at `-O1` every local has a frame home of its width laid
  out top-down in declaration order, register locals included, so this put `sp1` at 0x50 and kept `sp2` at 0x3C.
  Moving one record alone: 164 and 173; both: 164 -> 155, and 9 -> 0 after the subscript.

decomp-repair families written from this (Rust only): `scaled_byte_offset_subscript` (the subscript and the index
orders, as single children, and each half alone) and `ido_frame_local_interleave` (plain locals placed among the
register locals in every order and gap, all at once, ranked by first use: both records went to the gap just after
the register local their loop assigns from them). Before them, `prove_chain.py --families all --max-judged 0` judged
all 576 children of the library on the frame-fixed source and none improved on 155.

Failed experiments that would otherwise be repeated:

Earlier sessions padded the frame (`s32 pad[2]`, `pad[4]`, `pad[5]`, `pad[6]` before or after the records: 168-177,
frames 0x68-0x78) and swapped the two records (173): padding moves the whole block, never one record. Dropping
`register` from the last pointer: 1102. Local repair families (21 trials) found nothing.

What is controlled evidence and what is one function:

One function; each edit's score alone and combined is measured above on the app's judge. The declaration-order
frame homes agree with the controlled probes in `ido-fault-thread-frame-pads-and-predecessor-context.md`. The
operand-order explanation is a hypothesis (IDO is proprietary).
