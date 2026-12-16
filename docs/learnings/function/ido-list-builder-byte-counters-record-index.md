---
title: IDO -O1 list builder: byte register counters, a record index and a same-type base cast (40 -> 0)
kind: function
compiler: ido-5.3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-16
---

What the function (or case) looked like and the exact compiler and flags:

A 114-instruction N64 list builder (IDO 5.3 `-O1 -mips1 -G 0`): a loop over the entries of row `arg1` of a global
byte table (`D[arg1]` entries, each 3 bytes, rows 0x4B0 bytes apart), filling at most 200 records of another
table with three calls per entry. The saved best (40) had every instruction right but the frame (`-0x50` against
`-0x48`, so every `sp` offset was 8 off) and five register rows: m2c's `register s32` counters stepped as
`v = (v + 1) & 0xFF;`, an unused `register s32 var_s5` (the target saves `$s0..$s4`, `$s6`, `$s7`: deleting it
moves the pointers down a register, 125), the element address as `(D + (arg1 * 0x4B0)) + (i * ((0, 3)))` (the
comma fence is the permuter's; `* 3` alone gave `sll 1; addu` where the target has `sll 2; subu`) and the count
read twice as `D[arg1]`.

The source change, and the measured result before and after (scores, the judge used):

Measured with `fast_judge.py` (the app's `judge-worker`), confirmed by `compile_and_diff` (matched, 114
instructions, linked bytes identical).
1. The counters `register u8` with `v++`, and the unused `var_s5` `register u8` too: 40 -> 25 (the frame right).
   Each alone: 40 and 40; the counters `u8` keeping their masks: 479.
2. The element address as a record index, `p = (u8 *)&((Tbl *)D)[arg1].e[i];` with
   `typedef struct { u8 b[3]; } Ent; typedef struct { Ent e[400]; } Tbl;`, and both count reads as
   `((u8 *)D)[arg1]`: 25 -> 0. Alone: the record 30, the casts 25, the record and one cast 15.

Decomp-repair families: `ido_register_byte_counter` (step 1 as one child; `_only` without the unused local) and
`ido_record_element_index` (step 2 as one child; `_plain` the record alone, `ido_cast_base_subscript` the casts
alone).

Failed experiments that would otherwise be repeated:

- Every spelling of the byte sum gave one instruction stream (40 tried: the base first or last, `(s32)`/`(u32)`
  integer sums, `&(B)[..]`, `&B[..]`, `* 1` fences, `(s32)i * 3`, `(i << 2) - i`); `grid.py` printed the "compiled to
  identical instructions" hint for all of them.
- Every spelling of the count read on its own (`*(D + arg1)`, `arg1[D]`, `(s32)`/`(u32)`/`(u16)` subscripts,
  `arg1 + 0`, `arg1 << 0`) kept the index first; `D[arg1 * 1]` moved it at the first read only, and the base
  declared `s32`, `void *`, `u32` or `u16 *` with casts at the uses changed nothing.
- K&R parameters (`u8` declared after the list) changed nothing; `s32` parameters 1220.
- A `for` loop in place of m2c's `goto loop_1` ladder scores the same as the ladder (25 at that step), so either
  form matches.

What is controlled evidence and what is one function:

Controlled (a three-line probe, IDO 5.3 `-O1`): `int f(u8 a) { g(); return D[a]; }` with `extern u8 *D;` loads `a`
into the lower temporary and writes `addu $t8,$t6(a),$t7(D)`; `((u8 *)D)[a]` loads `D` first and writes
`addu $t8,$t6(D),$t7(a)`; with an `s32` subscript both spellings put the base first. So a same-type cast on the
base is a byte difference for a narrow subscript (hypothesis: the cast is a node of its own in the front end's
tree, which makes the base the operand evaluated first).
One function: the record index (a three-line probe of the sum alone gave the same code for both spellings), and the
frame homes of `register` locals by declared width (consistent with `ido-flood-fill-byte-register-frame.md`).
