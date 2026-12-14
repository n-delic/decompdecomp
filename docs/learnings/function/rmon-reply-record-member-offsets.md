---
title: rmon reply record member offsets
kind: function
compiler: sn-n64-281 -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: observation
date: 2026-12-14
---

What the function (or case) looked like and the exact compiler and flags:

A 14-instruction libultra rmon reply in an N64 bowling game (SN 2.8.1, the function's own profile above): it copies
one byte from the request, zeroes two fields of a 16-byte reply record on the stack and calls
`__rmonSendReply(&reply, 0x10, 1)`. The target passes `addiu $a0, $sp, 0x10` and stores `sb 0x14($sp)`,
`sh 0x16($sp)`, `sw 0x1C($sp)` in a 0x28-byte frame. The entry also held `j <self>; nop` (a `for (;;)` stub that
belongs before the function), which no C reaches.

The source change, and the measured result before and after (scores, the judge used):

- Boundary: `propose_change trim_start` to the real prologue (the two stub words become padding). The app needs
  every claim on the function released first; it also refused several times with "the project or original image
  changed" while other agents' work landed, and a retry loop got it applied. The function is renamed to its new
  start address.
- The saved best's packed guess `struct { u8 a; u16 b; u32 c; } s;` (406 with the stub, 206 without) gives a
  0x20 frame and members at 0x10/0x12/0x14. Laid out at the target's offsets,
  `struct { u8 pad0[4]; u8 a; u16 b; u8 pad1[4]; u32 c; } s;` (a 4-byte header, 16 bytes in all, the length the
  call passes) fixes the frame and every stack row: 60 left.
- The last rows are the two zero stores: the target stores `c` before `b`. Writing `s.c = 0;` before `s.b = 0;`
  gives 0. Each edit alone does not reach 0, so decomp-repair `local_record_target_offsets` offers the layout alone
  and the layout plus the target's store order as one child; that child scores 0 from the exact 406 saved best
  (`decomprepair propose --only local_record_target_offsets`, then `fast_judge`).

Failed experiments that would otherwise be repeated:

- `prove_chain --families all` on the saved best stopped at 7 (`allocation_lever` swapped the stores; no family
  moved the record's members). The frame-size families (`frame_gap_scaffold`, `unused_frame_padding`) only add an
  unused array outside the record, which keeps the members at the wrong offsets.

What is controlled evidence and what is one function:

One function. The rule it rests on is plain C layout: a record passed by address keeps its members at fixed offsets
from that address, so the target's stores above the `addiu $aN, $sp, K` give the layout directly.
