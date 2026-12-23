---
title: A light setup switch read through record pointers set before the switch, and a byte index that must be declared volatile (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-23
---

A 972-instruction N64 pass: a `switch` on a light count converts float colours to bytes (`c.le.s` against `0x4F000000`,
`trunc.w.s`, `or` with `0x80000000`), sends light packets, then draws sprites between two calls that swap the graphics
state. Its saved best was an m2c draft at 62439 with every byte of the lights a global of its own.

What the source has (typed rewrite 3999 at the first compile, then 1993, then 0; the app's judge accepted the bytes):

- One light record with `u8` colours and `s8` directions, each colour byte `col = colc = value` (the copy at `+4` is stored first).
- The scene's colour and light records read through pointer locals set BEFORE the switch. In each case's first block cse
  knows the pointer and folds the read to the symbol (`lwc1 %lo(SYM)`); past the first conversion's join it doesn't, and the
  later reads are `0x3c($a0)`. m2c's mix of a global and a record member for one field is this.
- The switch value and a later loop counter are one local: the target keeps the count in `$s0` before any call. Two locals
  cost another saved register and 8 bytes of frame (3999 -> 1993).
- A stack pointer slot inside a 0x40-byte copied area is a member of the copied record.
- `lbu; sll 24; sra 24` on a global byte is a `volatile` declaration with a signed read. Alone 565 -> 0.

What failed: a plain `s8` or `u8` declaration (one `lb`, 565), and `(s8) *(volatile u8 *) &G` at the read (the address goes to a
register, 660). The qualifier has to be on the declaration.

Repairs: decomp-repair rules `signed_byte_extern_volatile` and `signed_byte_member_volatile_symbol` (#5068), both controlled on
this function. Grouping the light's byte symbols into a record is on the repair list; the rewrite is evidence from one function.
