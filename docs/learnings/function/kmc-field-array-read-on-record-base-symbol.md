---
title: A row-table read m2c writes as (i * K) + D_X is a field array of a record whose base symbol is lower (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

A 39-instruction N64 setter (`f(s16 i, s32 j)`), `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2`. It fills six words of a
record slot and copies one word from a table of 0xE8-byte rows. The target builds the table's address whole
(`lui $a0, %hi(D_800E8784); addiu $a0, $a0, %lo(D_800E8784)`, not folded into the load), and adds it to the row
offset after the column shift: `sw $a1, 0x10($v1); sll $a1, $a1, 2; addu $v0, $v0, $a0; addu $a1, $a1, $v0`.
m2c's draft had the add right after the `addiu`: one reordered row, score 60. In the `-da` dumps the add and the
shift have the same sched2 priority, so `rank_for_schedule` keeps their RTL order, and in the draft's RTL the add
comes first.

The source change, and the measured result before and after (scores, the judge used):

```c
extern char D_800E8784[];                          /* 60 */
temp2 = (i * 0xE8) + D_800E8784;
temp = (s32 *)((j * 4) + (s32)temp2);
M2C_FIELD(rec, s32 *, 8) = (s32) *temp;
```
```c
typedef struct { s32 a; s32 b[57]; } Tab;          /* 0: 0xE8 bytes */
extern Tab D_800E8780[];
M2C_FIELD(rec, s32 *, 8) = D_800E8780[i].b[j];
```
`D_800E8784` is the field at `+4` of a record array whose base is `D_800E8780`: a matched neighbour reads
`D_800E8780 + i * 0xE8`, another `D_800E8858` (base + 0xD8) with the same stride. Judged with the app's judge
(`fast_judge.py`, then `compile_and_diff`: matched, byte-identical). The field's constant offset is what makes GCC
build `D_800E8780 + 4` as an address of its own and expand the column term before adding it (hypothesis from the
dumps, not traced in expr.c).

Failed experiments that would otherwise be repeated:

- Every spelling of m2c's sum (operand order, `(s32)` casts, `&((s32 *)temp2)[j]`): 60 or 70; three compile to
  identical instructions.
- The two temporaries' statements in each of 28 placements among the stores: all 60.
- `off = j * 4;` first: 420. One expression `(j * 4) + ((i * 0xE8) + D)`: 1080.
- A row type on `D_800E8784` itself: `((s32 (*)[58])D_800E8784)[i][j]` 865, `((struct { s32 b[58]; } *)D_800E8784)[i].b[j]` 665.
- The record base written as `(D_800E8784 - 4)` cast to the record: 815 (folded back; the base must be a real extern).
- On the right base: `(&D_800E8780[i])->b[j]` 815, `*(D_800E8780[i].b + j)` 1280, a `Tab *t = &D_800E8780[i]` local
  510, an `s32 *b = D_800E8780[i].b` local 60.
- The library's children on the saved best (400 of 486 judged, `prove_chain --families all`): none below 60.

No JSON rule can write it yet: a template can't compute `D_(X - 4)` from `D_X`, and a site can't rewrite the extern.
Repair list request 1797897355-d283 (`field_array_record_base`).

What is controlled evidence and what is one function:

One function. When a table symbol's row stride matches a matched neighbour's reads of a lower symbol, try the field
form on that lower symbol before respelling the sum.
