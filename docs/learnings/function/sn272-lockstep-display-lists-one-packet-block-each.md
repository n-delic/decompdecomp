---
title: sn272 lockstep display lists one packet block each
kind: function
compiler: SN GCC 2.7.2 (sn-n64-272-0006), -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

A 74-instruction N64 matrix setup that appends the same command to two display lists, twice. The target loads both
cursors first, copies each (`lw $v0; lw $v1; move $a0,$v0; addiu $v0,8; move $a2,$v1; addiu $v1,8`), then stores the first
list's cursor and words and the second's. The saved best (saved under sn-n64-272-0004) followed that instruction order:
both pointers read first, the words and steps interleaved, `do { } while (0)` fences. Eight agent notes chased the load
order as if it were in the source.

The source change, and the measured result before and after (scores, the judge used):

One packet block per command and per list, on a cursor declared as a pointer to an 8-byte record:
`{ Cmd *g = LIST_A++; g->w0 = K; g->w1 = v; } { Cmd *g = LIST_B++; g->w0 = K; g->w1 = v; }`. The scheduler makes the
lockstep order itself. Isolated judge, 0006: saved best 1160 -> 0 with only those blocks and the record type changed for
the cursors, the frame array and the float arguments; app: exact as a per-function profile (it was saved under 0004,
where the same C scores 875).

- The machine draft also stored to a wrong address: `M2C_FIELD(&LIST_B, s32 *, 0x6114) = ...`, where 0x6114 is the low half
  of LIST_B's own address (the listing leaves the second access through the `%hi` register raw). `symbol_low_half_offset`
  repairs that for `D_XXXXXXXX` names but not for a renamed global. With both offsets fixed and the packet blocks written,
  `prove_chain.py --families all` goes 1139 -> 1009 -> 1008 -> 308 -> 0 (`inferred_record_layout`,
  `stack_local_size_adjust`, `ido_stack_matrix_merge`, `stack_object_extent`).

Failed experiments that would otherwise be repeated:

- The same blocks on the `void *` cursors, `g = A; A = g + 1;`: 1610. The typed postfix step is what decides it
  (docs/learnings/finding/cursor-postfix-on-typed-record-pointer.md).
- De-interleaving the saved best but keeping its `s32 *` locals and byte steps: 2195.
- The matching C at `-O1`: 3376 under 0004 and 0006.

What is controlled evidence and what is one function:

One function; the scores are single edits on the same source. The two repair gaps are on the repair list.
