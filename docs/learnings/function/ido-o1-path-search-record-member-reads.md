---
title: IDO -O1 register rows all through a path search: byte pointers were a counted record list
kind: function
compiler: IDO 5.3 -O1 -mips1
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags: a 596-instruction recursive path search
(`-O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul`) over a list whose first byte counts 4-byte records. Its best
(805) had every opcode right, 143 register rows and 9 operand rows, and stayed there for days of declaration swaps and
local repairs. The rows started at `addu $s5, $t6, $t8` (ours `$t8, $t6`), then `lb $t0, 0x12($t6); lb $t1, 1($s5)` with
the two loads the other way round, and every later temporary was one step round.

The source change, and the measured result before and after (scores, the judge used): the byte pointer is a pointer to
`struct { u8 x; s8 y; u8 r; s8 dir; }` and the list `struct { s8 n; Node e[1]; }`, so the walk is `p = &list->e[list->n];`,
`p->y`, `p++`. Written that way in one go it was 10, then 0 (the app's judge). Reduced to the edits that matter, in the
order in which each is a gain:

| edit | alone | chained |
|---|---|---|
| saved best | 805 | 805 |
| the last case's `default:` dropped, `return 0;` once after the `if`/`else` | 795 | 795 |
| `do { } while (f() & 0xFF);` as `do { v = f(); } while (v != 0);` on the sibling arms' `register u8` | 765 | 755 |
| `(A == p[0]) && (B == (s8)p[1]) && (C == p[2])`, and the lone `if (C == p[2])`, read as record members | 1090 | 385 |
| `(*a * 4) + (u8 *)a` as `(u8 *)((u8 (*)[4])a)[*a]` (or the record's element) | 950 | 0 |

decomp-repair rules `switch_default_return_past_else`, `ido_empty_poll_loop_byte_local`, `byte_conjunct_member_reads` and
`counted_row_base_first` make these children, and applying them in that order reaches 0 from the best.

A field stored after `addiu $s5, $s5, 1` at one less than its offset is not a `p++` in the source: the element's address is
`base + n * 4 + 1`, and the `addiu` is found in a load's delay slot with the offsets around it adjusted (hypothesis: as1
moves it there; the member form gives it exactly).

Failed experiments that would otherwise be repeated: `*(s8 *)(p + 1)` for `(s8)p[1]`, the comparisons' sides swapped, and an
array member (`((union { u8 u[4]; s8 s[4]; } *)p)->s[1]`) all leave the score where it was; only named members move the
loads. A one-member record per read was partial (880 -> 480). `(u8 *)a + *a * 4` compiles like `*a * 4 + (u8 *)a`. Swapping
declarations or adding a pad local was worse (839 to 1055).

What is controlled evidence and what is one function: every edit's score alone and in combination was measured on this
one function with the exact judge; why ugen loads a subscript operand before a member one is a hypothesis.
