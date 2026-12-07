---
title: agbcc constant RAM addresses folded by move2add
kind: finding
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-04
---

What the function (or case) looked like and the exact compiler and flags:

A 32-instruction leaf of a GBA game (`old_agbcc -mthumb-interwork -O2`): `G1 = arg0->f10; G2 = -1;` then six calls and a
callback store, with G1 at 0x03000A50 and G2 at 0x03000A9C. Target: `ldr r1, =0x03000A50; ldr r0, [r4, #0x10];
str r0, [r1]; ldr r1, =0x03000A9C; ...`.

Two rules, both read in agbcc's source:
- `reload1.c` `reload_cse_move2add`: after allocation, a hard register known to hold an integer constant that is set to
  another integer constant becomes `adds rN, #delta`. m2c's `*(s32 *)0x03000A50 = ..; *(s32 *)0x03000A9C = -1;` therefore
  gives `adds r1, #0x4c` for the second address. Symbols (`extern s32 D_03000A50;`) are not CONST_INTs, so each address
  stays its own literal-pool load, as in the target.
- `expr.c` `expand_assignment`: an ordinary store expands the destination (`to`) before the source, so `G1 = p->f;` loads
  the address before the field. m2c's `temp = p->f; G1 = temp;` loads the field first and swaps r0/r1.

The source change, and the measured result before and after (scores, the judge used):

Saved best (staged copy, integer addresses) 25. Copy written into the store, integer addresses: 550 (the add). Symbols,
copy kept: 25. Symbols and the plain store: 0 (standalone judge, then the app's compile_and_diff). decomp-repair
`ram_address_symbol_inline` offers the symbols alone and the symbols with single-use copies written into their stores.

Failed experiments that would otherwise be repeated:

The search that reached 25 kept the staged copy because each edit alone is no better; `base_offset_member_index` and
the KSEG0-only `raw_addr_deref_to_extern_symbol` produce nothing here.

What is controlled evidence and what is one function:

Both rules are read in the compiler source; the scores are one function. I/O registers (0x04...) were written as
integer-address macros by GBA games, so the family leaves them alone.
