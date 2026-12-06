---
title: IDO emits the stores of one source line in reverse
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: controlled
date: 2026-12-06
---

What the function (or case) looked like and the exact compiler and flags:

Twelve object initialisers in an N64 IDO 7.1 game (18-25 instructions each): halfword and float constant stores
through `arg0`, plus two small float setters. Each was stuck at 20 or 30 with only the store order wrong. The
target materialised the constants in source order (`li $t7,0x1E9; li $t8,1`) but stored them in another order
(`sh $t8,0xA6; sh $t7,0x9C`). Written on separate lines, IDO kept the source order of the stores; swapping the two
lines swapped the registers as well (20 -> 30).

The source change, and the measured result before and after (scores, the judge used):

Joining the stores onto one source line, `M2C_FIELD(arg0, s16 *, 0x9C) = 0x1E9; M2C_FIELD(arg0, s16 *, 0xA6) = 1;`,
was exact (20 -> 0, the app's judge, linked bytes identical). Stores on one line come out in reverse, while the
constant registers keep the order the line writes them in. Where the target's stores were the reverse of three
lines, the three joined in reverse source order matched (30 -> 0). The same held for two float statements
(`D4 = D8 / a; E0 = DC * a;` on one line) whose register allocation was the only difference. Matched:
func_8031CABC, 8031CBD0, 8031CF94, 8031DFCC, 8031D5EC, 8031D86C, 8031D738, 8031DBF8, 8031E258, 8031DACC, 8031C4E8,
8031C600, 8031C96C, 8031CCE8, 8031D4D4.

Controlled: in a test with a `T *` struct parameter and every statement on one line, the first three stores came
out `A6, 9C, 0` for every source order of them; the same statements on separate lines kept source order. Why line
boundaries matter is a hypothesis (IDO's line-number bookkeeping fencing the scheduler), not read in the compiler.

Failed experiments that would otherwise be repeated:

All 720 orders of the six halfword stores (lines kept separate, floats before or after): best 20. Constant locals in
any order, three locals, comma and nested assignments (`p[a] = (p[b] = 1, 0x1E9)`): 30-45. Struct, array and
`u16` spellings, chained `=` for the shared 0x40: 30-760.

What is controlled evidence and what is one function:

The line effect is controlled (same statements, only the line breaks changed); the decomp-repair family
`same_line_store_reverse` emits both joined orders.
