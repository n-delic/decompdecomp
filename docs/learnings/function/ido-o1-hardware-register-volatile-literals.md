---
title: IDO -O1 hardware registers read through symbols are volatile literals, and order-only rows left are the instruction set (2010 -> 0)
kind: function
compiler: ido-5.3 -O1 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 39-instruction N64 leaf in a game whose default is IDO 5.3 `-O1 -mips1`: a constant 7 and four memory-mapped register
reads stored as bytes, twice (the cartridge bus timings, kept in two handle records: SDK C, not assembly). Every load is
`lui $t7, %hi(reg); lw $t8, %lo(reg)($t7)`, the address and the value in two registers, beside its own store. m2c wrote the
registers as externs (`(s8) D_A4600014[0]`, `(s8) D_A4600018`), and eight sessions looked for a statement order or a
barrier that would stop the loads moving above the stores.

The source change, and the measured result before and after (scores, the judge used):

fast_judge under the two instruction sets, every other flag the same; the app's judge recorded 0 for the last one:

| C | -O1 -mips1 | -O1 -mips2 |
| --- | --- | --- |
| saved best, registers as externs | 2010 | 1420 |
| the same externs made `volatile` | 2010 | 1420 |
| reads as `*(volatile u32 *) 0xA4600014`, stores unchanged | 60 | 0 |
| those reads, the stores as two records' members | 60 | 0 |
| records' members, the reads still externs | 3670 | 4515 |

The reads are the whole fix (decomp-repair rule `ido_register_symbol_volatile_literal`, every register in one child). The 60
left under `-mips1` is one `addiu $t5, $zero, 7` that the target has before the previous statement's `sb`: as1 schedules it
there only under `-mips2`. So order-only rows on exact C are a reason to judge the other instruction set.

The app's probe did not try `-O1 -mips2`: it swaps the instruction set only when the target's loads show one, and here each
`lw` is followed by a `lui $at`, neither a `nop` nor a use of the value, so nothing shows. (Requested as an app change: one
probe of the other set when nothing shows.)

Failed experiments that would otherwise be repeated:

`-O2 -mips2` with the records and volatile literals is 5450 (the records' addresses are shared in `$v0`); earlier sessions had
the externs at 1130 there, which made it look like the closer profile. A pointer local for the first register was 2910, a
`volatile` store of the constant 1445 (`-O2`), as their notes record.

What is controlled evidence and what is one function:

The table is one function, each row measured. The explanation (a literal is not a symbol the assembler can order, and as1's
list scheduler differs by instruction set) is a hypothesis: IDO has no source to read.
