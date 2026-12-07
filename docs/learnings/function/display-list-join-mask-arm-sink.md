---
title: a join mask sunk into the guarded block, and a dead init that keeps the two tests apart (75 -> 0)
kind: function
compiler: sn-n64-272-0001 -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-06
---

What the function looked like: a 339-instruction N64 display-list drawer. m2c's shape:
`v = 0; if (s == 5) { v = x * 16; } v &= 0xFF; if (s == 5) { packet(0xFA000000, v | ~0xFF); call; packet(0xFA000000,
(v ^= 0xFF) | ~0xFF); call; return; } ... i = 0; do { ... } while (i < 5);`. Six agents stopped at 75 with 15
register-only rows: in the `s == 5` block the target keeps the masked value in `$s0` and the block's call-crossing
values (cursor address, mask `-0x100`, the 4th-argument copy, `0xFA000000`) in `$s1`, `$s2`, `$s3`, `$s4`; ours gave
the block's values `$s0..$s3` and the masked value `$s4`; the loop's row and colour were swapped too.

Why (local-alloc.c and jump.c of the SN 2.7.2 source): local-alloc allocates each block's local quantities before
global.c sees any value that crosses blocks, so a masked value computed at the join is always coloured after the
block's constants. Only a value local to the block can take `$s0` first. The block's three constants have equal
`QTY_CMP_PRI` (3 refs, the same life) and are coloured in birth order; the target's order (mask, copy, `0xFA000000`
last) needs the constant's life one insn longer, which assigning the mask inside the first packet's word gives.
Removing the join statement lets `thread_jumps` walk back from the second `s == 5` test to the label and redirect the
first branch past it (the target keeps both tests); any statement at the join stops the walk. The redundant `i = 0;`
(the loop counter's own init, repeated) is deleted as dead by flow later, so it emits nothing, and reorg then fills the
second test's delay slot with the block's `andi`.

The source change and measurements (fast_judge, confirmed by the app's compile_and_diff: matched, linked bytes
identical), from the saved best:
- `v &= 0xFF;` at the join replaced by `i = 0;` and the block's reads written `s32 a; ... (a = v & 0xFF) | ~0xFF ...
  (a ^= 0xFF) | ~0xFF`: 75 -> 0.
- the sink alone: 210 (the tests are threaded); the `i = 0;` alone: 365.
- `s32 a = v & 0xFF;` as the block's first statement instead of inside the packet: 70 (the constants keep birth order);
  computing `a ^= 0xFF` before the second packet's first word: 60 (registers right, `xori` scheduled before the store).

Failed experiments: four- or one-deep `do { } while (0)` around the statements of the block (70 to 510), the packet
words in the other order (210 to 950), an `else` for the zero (bnel instead of bne), `u8`/`u16` copies of the mask in
the block (205 to 1100), a fresh load of the state for the second test (an extra `lbu`).

Library: decomp-repair `join_mask_arm_sink` offers the sink with the guard as one child (and the sink alone).
Controlled evidence: one function, every number above judged.
