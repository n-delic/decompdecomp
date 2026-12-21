---
title: a pair column in a halfword table is written [row][col * 2 + 1], not as a record member
kind: finding
compiler: SN GCC 2.7.2 (sn-n64-272-0006) -G0 -mips3 -O2 -mgas
evidence: controlled
date: 2026-12-21
---

A 243-instruction N64 menu text loader reads one `u16` out of a table with two halfword globals as indexes: rows of 12
bytes, pairs of 4, the second halfword of the pair. The target scales each index on its own and loads the column after
the row's shift: `sll 1; addu; sll 2; lui; lh; addu $v0, $v0, $a0; sll $v1, $v1, 2; addu $v1, $v1, $v0; lhu $v1, 2($v1)`.

With every other instruction exact, only the spelling of that one read changed (`fast_judge.py`, the profile above):

| the read | score |
| --- | --- |
| `extern u16 T[][6]; T[row][col * 2 + 1]` | 0 |
| `struct { u16 e[6]; } T[]; (&T[row])->e[col * 2 + 1]` | 0 |
| the same record, `T[row].e[col * 2 + 1]` | 20 |
| `struct { struct { u16 a, b; } e[3]; } T[]; (&T[row])->e[col].b` | 10 |
| the same record, `T[row].e[col].b`; or `u16 T[][3][2]; T[row][col][1]` | 335 |
| flat `u16 T[]; T[row * 6 + col * 2 + 1]`, or a cast `((u16 *) &T[row])[col * 2 + 1]` | 1175 |

- 335 has one shift fewer: the nested records and the three-dimensional array sum `row * 3 + col` first and shift once
  by 4. An extra `sll` in the target means the two scales were not the same subscript chain.
- `(&T[row])->` keeps the row's address apart from the column (335 -> 10) with the record type unchanged.

In the same function the rows of two byte tables cleared by nested loops needed `extern char A[][3], B[][3];` and
`B[t][j] = 0; A[t][j] = 0;` (0). The search's stepped cursors with inner copies scored 15 (the inner counter's
`move $a0, $zero` came after the copies), and the flat `B[t * 3 + j]` or a cast to `char (*)[3]` 705.

The saved best was 5485 under build 0004 and 1860 under 0006 unchanged; dropping a third call argument the callee does
not take gave 535, naming the two globals the target names instead of `SYM + 0x10` and `+ 0x20` 35, the halfword table
15, the byte tables 0. The table above is controlled within this one function; the mechanism was not traced in the
compiler's dumps.
