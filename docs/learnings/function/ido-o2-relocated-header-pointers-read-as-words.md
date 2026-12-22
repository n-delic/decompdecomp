---
title: IDO -O2, a header's offsets turned into pointers: test the field as a pointer, add to it as a word
kind: function
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
---

A 99-instruction function that relocates a loaded file's header: seven fields are tested against NULL and get the
header's address plus 0x10, one of them is an array whose elements are relocated in a loop, and one goes to a call. The
target loads each field twice, `lw $t6, 0x28($a0); beql $t6, $zero, L; lw (next field); lw $t7, 0x28($a0); addu; addiu;
sw`, and its loop is a remainder loop (`andi $a1, $v1, 0x3; negu $a1, $a1`) followed by four copies. The function's
profile was `-O1`; `beql`, filled delay slots and no nops after loads say `-O2 -mips2`.

Steps from the saved best (isolated judge, all under `-O2 -mips2`; the app then recorded 0 through `suggest`):

1. The remainder loop and the four copies as the loop they came from, `for (; n != 0; n--) { ..; p += 0x40; }`: 11000 -> 2970.
   uopt unrolls the written-out copies a second time, so no spelling of them is exact.
2. The field tested as a pointer and read for the sum as an integer word, `if (*(u8 **)(p + k) != NULL) { *(u8 **)(p + k) =
   (u8 *)(*(u32 *)(p + k) + (u32)p + 0x10); }`, not `(u32)*(u8 **)(p + k)`: 2970 -> 345. With one type for both
   reads uopt keeps the first load; with two it loads again. With typed members: an `s32` member tested through
   `*(u8 **)&h->f`, or tested plainly and read through `*(u32 *)&h->f`; both are exact.
3. The two sums stored first and the local read back, `*(u8 **)(p + k) = SUM; q = *(u8 **)(p + k);`: 345 -> 175 -> 0. A sum
   written into the local is built in its register (`addu $v0; addiu $v0, $v0, 0x10`); the target uses a temporary
   for the first half (`addu $t8; addiu $v0, $t8, 0x10`), which moves every later `$tN`.

m2c's draft reaches 0 by the same steps and one more: `temp = load; p += 0x40; store at -0x3C(p)` as the store and then the
step (2765 -> 345).

Failed:
- One type for test and sum with the loop written out as a `for`: 2960.
- A `volatile` read in each test (what a matched neighbour used): 85. It reloads, but the parameter's copy `move $a2, $a0` goes
  before the first load and that block reads through `$a2`.
- The exact C under `-O2 -mips3 -32`, the profile most neighbours have: 1375.

decomp-repair rules: `ido_countdown_remainder_unrolled_for`, `pointer_null_test_word_reread`, `stored_relocated_pointer_reread`,
`stepped_cursor_temp_store_before_step`. One function: that two access types stop uopt sharing a load is seen on its seven fields,
not traced in the compiler.
