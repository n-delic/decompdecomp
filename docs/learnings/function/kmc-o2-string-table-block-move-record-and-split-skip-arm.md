---
title: A string table copied into the frame is a byte record assignment; a skip test is its own else-if arm (KMC GCC 2.7.2 -O2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 123-instruction credits drawer of an N64 racing game, gcc-2.7.2-kmc `-G0 -mips3 -mgp32 -mfp32 -O2` (the function's own
profile). The frame is 0x13A8: 0x10 of outgoing arguments, 0x1388 (100 strings of 50 bytes) and four saved registers. It
opens with GCC's movstrsi expansion: `or $v0, $a3, $a2; andi $v0, 3; beqz`, an `lwl`/`lwr`/`swl`/`swr` loop and a
`lw`/`sw` loop of 16 bytes each up to `+ 0x1380`, then an 8-byte `lwl`/`lwr` tail. The three strings it compares with lie
right after the table in rodata. Then a counted loop of 100 calls `strcmp` against them and adds 60, 40 or 10 to a y
position, drawing the string unless it matched the third.

m2c drafts the copy as two `do { M2C_FIELD(var_a3, u8 *, 0) = M2C_UNALIGNED32(M2C_FIELD(var_a2, M2C_UNK *, 0)); ... }`
loops into `u8 sp10;` (one byte), which scored 7894; an autopilot search had it at 7019.

The source change, and the measured result before and after (scores, the judge used):

1. The copy is one assignment of a byte record (the run-time alignment test is the compiler's, so the record must have
   byte alignment): `typedef struct { u8 name[100][50]; } NameList; extern NameList D_800D2E14; NameList list; list =
   D_800D2E14;`, and the loop indexes `list.name[i]`. 7019 -> 65 at the first compile (fast_judge, then the app's
   judge). Only `$s0`/`$s1` were exchanged: y and loop.c's reduced pointer to `list.name[i]`.
   The same rewrite on m2c's draft alone (record frame local, the rest of the draft as it was) is also 65.
2. The allocator's table (`explain_regs.py`): the pointer had 15 weighted references over 31 instructions (priority 1.45),
   y 15 over 37 (1.22), so the pointer took `$s0`. The skip test was its own arm with its own step:
   `} else if (strcmp(list.name[i], C) == 0) { y += 10; } else { draw(...); y += 10; }` in place of
   `} else { if (strcmp(list.name[i], C) != 0) { draw(...); } y += 10; }`. The second `y += 10` adds two weighted references
   (floor_log2 rises from 3 to 4) and jump2 cross-jumps the two tails back into one `addiu $s0, 10` at the join, so the
   instructions are unchanged: 65 -> 0, recorded by the app.

The library reaches 0 from the 65 state by itself with `loop_ref_weight_fence` (a loop-weight fence), so the second step
is not a gap. The first is: `block_move_struct_assign` declines m2c's draft (word stores typed `u8 *`/`M2C_UNK *` under
`M2C_UNALIGNED32`, and a one-byte frame local as the destination that must be retyped to the record): repair request
1797977387-4fd9, extending 1797893676-a2d0.

Failed experiments that would otherwise be repeated:

- Declaration order of y and the counter: 65 (no change).
- A block-local `u8 *name = list.name[i];` at the loop's head: 65.
- A user pointer stepped `p += 50` (in the body or in the `for` header): 260 and 65; the stepped form also moves the
  pointer's `addiu $sN, $sp, 0x10`.
- Pinned library `prove_chain` from the 7019 best: 1460 (`unaligned_word_memcpy`) -> 830 -> 680, then the cap; no child
  writes the whole copy as one assignment.

What is controlled evidence and what is one function:

Both steps are one function, each judged by the app (7019 -> 65 -> 0); the priorities are from the compiler's own
allocation dump for these sources. That jump2 merges the duplicated `y += 10` tails is read from the matched output (one
`addiu` at the join), not from a dump of the pass.
