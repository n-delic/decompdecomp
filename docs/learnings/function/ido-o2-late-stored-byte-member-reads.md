---
title: IDO -O2 controller pak init, a byte member stored first and read back in its siblings' sums, not held in a local
kind: function
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
---

What the function looked like: libultra's older controller pak init in an N64 puzzle game (124 instructions). The project
judges it at `-O1 -mips1`, where the saved best sat at 13434; `bnel` and filled delay slots say `-O2 -mips2`, and the
brief kept a closer attempt under that profile (435 in the isolated judge). What still differed there:

- target: `lbu $t6, 0x1a($t5)`, `andi $v0, $t6, 0xff`, sums from `$v0`, and `sb $t6, 0x64($s0)` last;
- ours: `lbu $v0`, no `andi`, sums from `$v0`, `sb $v0`; every later `$tN` numbered differently.

The source change, and the measured result before and after (exact judge, same profile):

| edit | score |
|---|---|
| start: `size = block->banks; ... p->first = size * 2 + 3; ... p->banks = size;` with `u32 size` | 435 |
| the store first, the member read back: `p->banks = block->banks; ... p->first = p->banks * 2 + 3; ...` | 35 |
| and the first sum's store moved above the two constant stores next to it | 0 |

The `andi` is the store's value narrowed to the member's `u8` and shared with the reads after it; the `sb` lands last by
scheduling, so its place in the target does not say where the source had it. The published SDK shape has these reads, and
written whole from that shape the function was exact at the first judge run.

Repairs: decomp-repair rule `late_stored_byte_member_reads` (#4479) makes the first step as one child, `store_pair_move`
(already there) the second: 435 -> 35 -> 0. The rule is not in the app until its library pin moves past that merge.

Failed experiments that would otherwise be repeated:

- `u8 size` for `u32 size`, nothing else changed: 560.
- the member reads with the now unused word local dropped: 38 against 35. Its home between the record pointer and the
  second id block is the frame's hole at 0x40; keep one unused `s32` there.
- `prove_chain.py --families all` from 435 (library 0.6.716): `byte_read_casts` 260, `store_pair_move` 240, then stalled
  at the cap of 400 judged variants. `stored_member_readback` needs the store above the reads already, so it has no child.

What is controlled evidence and what is one function: each row above is one edit judged alone on this function. That the
reads give the `andi` in other IDO -O2 functions is not tested.
