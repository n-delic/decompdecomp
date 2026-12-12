---
title: A pointer with a REG_EQUIV gets half the allocation priority
kind: finding
compiler: SN64 GCC 2.7.2 (sn-n64-272-0001), -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-12
---

What the function (or case) looked like and the exact compiler and flags:

A 947-instruction N64 function that scales four 0x20-byte matrices one after another (four unrolled blocks, each a
call, about twenty signed divisions by 4096 and three more calls), compiled with SN GCC 2.7.2 at `-O2`. After the
addressing matched, the last 42 rows were all callee-saved register swaps among the per-element address pseudos that
cse builds as `(plus base k)`.

`local-alloc.c` `update_equiv_regs` turns a constant REG_EQUAL note on a single set into a REG_EQUIV and then doubles
the register's `reg_live_length` ("decrease the priority of a constant register"). global.c sorts allocnos by the
integer `floor_log2(refs) * refs / live * 10000`, ties by allocno number. So two pointers with the same uses get
different saved registers depending on whether cse knew the value as a constant where the pointer was set:

- `p = &D[2]` that cse folds to `(plus q 26)` with a REG_EQUAL: live 89 becomes 178, priority 1123 becomes 561;
- `p = q + 26` written from another pointer variable cse no longer knows (the path that set it is more than nine jumps
  back): no note, priority 1123.

The replay in `alloc_roles.py` (which now follows find_reg's call and first-pass rules and agrees with the compiler on
all 127 allocnos of this function) named the three changes the target needed: two pointers at x0.5 (exactly that
doubling) and one tie broken the other way (a pseudo at 344 that had to be allocated after another 344: a declared
variable is numbered at its block's start, a cse pseudo where it is made).

The source change, and the measured result before and after (scores, the judge used):

Saved best 340. Giving each block its own `s32 h, t, firstHorizontal;` and writing the vertical gain as `h / 16 +
0xF80` (instead of `if (h < 0) h += 0xF; (h >> 4)`) together: 210 (fast_judge, the app recorded 210). Each alone: 340
and 1010. Writing the third and fourth matrices' pointers as constants (`&D[2]`) gave both pointers their REG_EQUIV and
the target's registers for them (fast_judge 245 with an unrelated store-address change it needed, 19 register rows
left), but moved the block-1 `m[2][2]` store's base from the column pointer to the row base.

Failed experiments that would otherwise be repeated:

- Reordering the five pointer declarations (all 120 orders): no effect, they are all numbered before the blocks' cse
  pseudos anyway.
- Constant pointers alone (`fourthRowOrigin = &D[2].m[1][0]`): cse relates the new constant to the oldest related
  class in the path, which was the block-1 `m[2][2]` store's pseudo (`sym+0x30`), not the row pointer: 2140.
- Inlining the row pointer's uses: 1296 to 1595.

What is controlled evidence and what is one function:

The doubling and the integer priority are read from the compiler's source and reproduced exactly by the replay on this
function's dumps (127 of 127). That the original had REG_EQUIVs on those two pointers is an inference from the what-if
on one function, not a match.
