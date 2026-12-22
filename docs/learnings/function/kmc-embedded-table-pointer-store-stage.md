---
title: A table pointer assigned inside a field store's value is staged with the store's address and a base local (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 183-instruction N64 HUD function (KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`) with two twin blocks, one per player:
each picks a table index (`x % 21 + k`), then stores three 5-bit fields of a word table entry into three display
fields, each followed by a call. The saved best scored 60, one reordered row in the second block: the target builds
the table's address before scaling the index,

```
lui $v1, %hi(obj); lw $v1, %lo(obj)($v1)
lui $v0, %hi(table); addiu $v0, $v0, %lo(table)
sll $s0, $s0, 2
addu $s0, $s0, $v0
```

and ours put the `sll` right after the `lw`. m2c had written the second block's first store with the pointer assigned
inside it:

```c
(*(s16 *)((s8 *)D_800F5F3C + 0x18E)) = (s16) (temp_s1 + ((u32) (*(temp_s0_2 = (var_s0 * 4) + gLookupArrayA) & 0xF800) >> 0xA));
```

while the first block (already matching) was spelled as three statements: the field's address in a `s16 *` local, the
table pointer through a byte-pointer copy of the table, then the store.

The source change, and the measured result before and after (scores, the judge used):

The second block written like the first:

```c
temp = (s16 *)((s8 *)D_800F5F3C + 0x18E);
{ u8 *bp = gLookupArrayA; temp_s0_2 = bp + var_s0 * 4; }
(*temp) = (s16) (temp_s1 + ((u32) (*temp_s0_2 & 0xF800) >> 0xA));
```

60 -> 0 (`fast_judge.py`, then the app's `compile_and_diff`). A block-local form scores 0 too
(`{ s16 *dst = ...; u8 *bp = gLookupArrayA; temp_s0_2 = (var_s0 * 4) + bp; *dst = ...; }`), which is what
decomp-repair's `embedded_table_pointer_store_stage` rule emits (RetroReversing/decomp-repair#4031).

The `.s` from cc1 shows the cause directly: with the staged spelling cc1 writes `lw $3,D_800F5F3C; la $2,table; sll`,
with the embedded one `lw; sll; la`. The RTL is emitted in statement order and the first scheduler breaks equal
priorities by that order, so the address that is expanded first is the one scheduled first (a hypothesis read from the
dumps, not checked line by line in sched.c).

Failed experiments that would otherwise be repeated:

- Store address staged in `temp` alone, assignment left embedded: 60.
- Assignment split out with the base copy but no staged store address: 270 (the `la` then goes before the `lw` of the
  object).
- Split out without a base copy (`temp_s0_2 = (s32 *)(gLookupArrayA + var_s0 * 4)`, `(s32 *)gLookupArrayA + var_s0`,
  `&((s32 *)gLookupArrayA)[var_s0]`): 240 alone, 60 with the staged address.
- In the first block, every spelling of the pointer without the `bp` copy: 120.
- `prove_chain.py --families all`: 400 children judged, none below 60.

What is controlled evidence and what is one function:

One function, two blocks of it: the first block's spelling transferred to the second. The rule's child was judged 0
by the same judge.
