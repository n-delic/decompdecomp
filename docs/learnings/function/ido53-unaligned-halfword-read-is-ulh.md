---
title: Two bytes read through $at are one __unaligned halfword load (as1's ulh) (IDO 5.3 -O2)
kind: function
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: observation
date: 2026-12-22
family: unaligned_halfword_read
---

A 34-instruction N64 resource-table reader: it reads an 8-byte header through a copy routine, checks the index against
the count, reads a 16-byte row into the caller's buffer and returns the row's first halfword. The function's profile was
`-O1` (saved best 1030); the target keeps a parameter in `$a3` and fills its delay slots, which is `-O2`.

Its last rows were `lb $at, 0($t9); lbu $v0, 1($t9); sll $at, $at, 8; or $v0, $v0, $at`. That is as1's `ulh` macro:
the high byte goes through `$at`, the assembler's own register, which the compiler never gives to an expression.
m2c writes it as two byte reads, and those are always `lb $t0; lbu $t2; sll $t1; or $v0, $t1, $t2`.

The source change, and the measured result (fast_judge, all under the `-O2` profile above):

| source | score |
| :-- | --: |
| m2c draft: `s32 sp18;` and `(M2C_FIELD(arg0, s8 *, 0) << 8) \| M2C_FIELD(arg0, u8 *, 1)` | 22 |
| draft with `return *(__unaligned s16 *) arg0;` | 2 |
| draft with the header as `s32 sp18[2];` (8 bytes are read into it, `sp18[0]` is the count) | 20 |
| both | 0 |

- `__unaligned` is a keyword IDO 5.3's cfe accepts without a pragma or a flag. A `#pragma pack(1)` record is likely what
  the game had, but the app refuses pragmas, so it was not measured.
- An `s32` local that a callee fills with 8 bytes writes past itself: the two stack rows were that wrong size.

Failed experiments that would otherwise be repeated:

- Every byte spelling (`p[1] | (p[0] << 8)`, casts or `M2C_FIELD`) leaves the four `$at` rows: 20 at best.
- The saved best came from searching at `-O1`: no spelling there reaches it. The app had already kept a 20 under `-O2`.

What is controlled evidence and what is one function: the two edits were measured alone and together on one function. That
`$at` marks an assembler macro follows from its being reserved for as1. The unsigned form (`lbu $at`, a `u16` pointer)
is not measured.

The permuter: decomp-repair rule `unaligned_halfword_read` (#4144) writes the load when the assembly has it through
`$at`; with the existing `ido_sp_frame_gaps` the m2c draft goes 22 -> 2 -> 0 with no hand edit.
