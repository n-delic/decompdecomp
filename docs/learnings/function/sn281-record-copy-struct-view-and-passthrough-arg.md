---
title: SN 2.8.1 record copy: a struct view reloads the guard field, and the caller's $a1 passes through
kind: function
compiler: sn-n64-281 -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: observation
date: 2026-12-14
---

What the function (or case) looked like and the exact compiler and flags:

A 113-instruction N64 setup routine (SN64 GCC 2.8.1, the flags above): it calls a loader with a global record's
address, tests the record's word at 0x1C, copies four fields (two halfwords, two words) into the parameter's
record, picks constants by three `strcasecmp` calls and ends with a loop. m2c read the record as `extern s32 D_x;`
with `*(T *)((s8 *)&D_x + off)` reads, and the call as `f(arg0, &D_x, &D_y, 0)`.

The source change, and the measured result before and after (scores, the judge used):

- The target reads `lw $v0, 0x1c($s1)` twice: for the test and again after the two `sh` stores to the parameter's
  record. The cast form let cse keep the test's register across those stores (one `lw` missing, three register rows).
  Retyping the symbol as `extern struct { u8 pad0[0x16]; u16 unk16; u16 unk18; u8 pad1A[2]; s32 unk1C; u8 pad20[4];
  s32 unk24; } D_x;` with member reads reloads it: 180 -> 5 (fast_judge, the app's judge-worker). Hypothesis, not
  checked in the compiler source: a struct member is a MEM_IN_STRUCT reference that a store through another pointer
  may alias, while a cast of a scalar symbol's fixed address is not.
- The target sets `$a0` to the record and never touches `$a1` before the `jal`: the caller's own second parameter
  passes through. `f(&D_x, arg1, &D_y, 0)`: 180 -> 175 alone, 0 with the struct view.
- decomp-repair `symbol_offset_struct_view` (families `symbol_offset_struct_view`, `passthrough_slot_exchange`,
  `symbol_offset_struct_view_passthrough`): the combined child scores 0 from the saved best of 180.

Failed experiments that would otherwise be repeated:

None; signatures.py reported the call as agreeing with the callee (it does not check argument rotation).

What is controlled evidence and what is one function:

One function. The reload behaviour of the struct view is observed, not traced in cse.c.
