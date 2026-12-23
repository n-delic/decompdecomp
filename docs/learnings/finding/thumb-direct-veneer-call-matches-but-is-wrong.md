---
title: a direct call to a _call_via_rN veneer matches the bytes but is the wrong program
kind: finding
compiler: old_agbcc -mthumb-interwork -O2
evidence: controlled
date: 2026-12-23
---

A 44-instruction GBA function ends by storing a function pointer in a record member (`str r1, [r0, #0x20]`) and then
`bl sub_XXXXXXXX`, where that address is a `bx rN; nop` veneer (`_call_via_r1`), here listed under a `sub_` name.
Writing `sub_XXXXXXXX(arg0);` scores 0, but it only calls the pointer because r1 happens to hold it. The source is
`arg0->callback(arg0);`, which also scores 0. When a `bl` target is a 2-instruction `bx rN` stub, write the call
through the value in rN.

Measured on the standalone judge for the same function: the saved best declared the code symbols as data
(`extern s32 sub_X;`, then stored the loaded word) and cleared a bit as `-0x21 & p->flags`: 415. Declaring the symbol a
function alone 570, a one-bit bit-field clear (`p->f = 0;`) alone 1415, both 70, then the call argument or the stored
pointer written inline 0. So each half needs the other (decomp-repair `thumb_code_symbol_value_address` with
`byte_mask_bitfield`).
