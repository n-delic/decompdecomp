---
title: KMC adds a table's address after scaling the index only for a declared array of records
kind: function
compiler: gcc-2.7.2-kmc
evidence: verified
date: 2026-12-22
---

A 29-instruction N64 leaf-like caller (vertex append, `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2`, exact with `-g`
added) reads a pointer from a table of six-pointer rows. The target scales the row index first, then forms the table's
address in `$a0` (`sll; addu; sll; lui $a0; addiu $a0; addu $v0, $v0, $a0; addu $a1, $a1, $v0; lw $a1, 0($a1)`).

The source that gives it: `typedef struct { f32 *v[6]; } Row; extern Row table[];` read as `table[i].v[j]`.
App judge, with `-g`: 615 (autopilot's byte sum, without `-g`) -> 0; 160 with the right source and no `-g`.

Failed (all with `-g`): `T *table[][6]` read `table[i][j]` 415 (the address is loaded first, into `$a2`);
`((Row *)table)[i].v[j]`, `(*(Row (*)[])table)[i].v[j]`, `(&((Row *)table)[i])->v[j]`, a base local 415;
integer sums 455 (the `lw` folds `%lo`); row pointer in a local 1000; static inline accessors 1150-1505.

Measured on one function. Why the declared record array expands differently is a hypothesis (the member of an array
element takes the variable-offset path that adds the symbol after the offset), not checked in the compiler source.
decomp-repair `two_dim_extern_row_record` covers the two-dimensional starting form.
