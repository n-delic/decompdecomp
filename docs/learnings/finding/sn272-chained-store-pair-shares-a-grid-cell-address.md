---
title: a pair of zero stores to one grid cell is chained, the store before it is not (SN GCC 2.7.2)
kind: finding
compiler: SN GCC 2.7.2 (sn-n64-272-0006) -G0 -mips3 -mgp32 -mfp32 -O2
evidence: controlled
date: 2026-12-21
---

A 127-instruction N64 function walks a board with two counted loops and clears the cells whose object has a given kind.
m2c's draft walks addresses with `goto` loops (3662). Written with a cell type it is nearly exact at once:

- the cell is `(board->grid + col)[row * board->w]`: the column is added to the base first, then the scaled row;
- both loops are plain `for` loops, and the cell is written out in full at each use, never kept in a pointer.

What is left is the tail `CELL.obj->state = 0; CELL.count = 0; CELL.obj = NULL;` (700): the target computes the cell's
address once for the last two stores. Those two are one statement, `CELL.obj = CELL.count = 0;`, 700 -> 0. Five functions
of the game have this body.

`same_value_store_chain` offers the run of three as one chain, which is not the source; the pair is on the repair list.

A neighbour of the same shape, a table lookup through a parameter: `D[i] = T[arg1 * 16 + arg2];` keeps the sum in `$v0`;
the target works in `$a1`, which is `arg1 = arg1 * 16 + arg2; arg1 = T[arg1]; D[i] = arg1;` (950 -> 0, decomp-repair
`parameter_table_lookup_in_place`).
