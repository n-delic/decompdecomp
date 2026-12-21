---
title: IDO -O1, an initialised object shares one lui $at per 16 bytes, an uninitialised one per 8
kind: finding
compiler: ido-7.1 and ido-5.3 -g3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: controlled
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

A run of float or word stores to neighbouring globals where one `lui $at` serves two, three or four of them. The
distance at which the `lui` comes back says how the object was defined in its file.

The rule (controlled: one unit, five floats of one record stored in order, the same result from both compilers):

- defined without a value, global or `static`: one `lui $at` per aligned 8 bytes (offsets 0 and 4 share, 8 and 0xC
  share, 0x10 has its own);
- defined with an initialiser (`S g = {1.0f};`), global or `static`: one per aligned 16 bytes (0, 4, 8 and 0xC share,
  0x10 has its own). The 16 are counted from the object's place in its section: behind a leading `double` 8 and 0xC
  share, and 0x10, 0x14 and 0x18 share;
- `extern`: every store has its own `lui` (from that entry's snippet, not repeated here);
- a member of an element of a large array inside a struct: the address is built in a register, no `lui $at` sharing.

So four stores to one 16-byte line behind a single `lui` mean `.data`, and a `lui` back at 8 means an uninitialised
object. The entry `ido-g3-defined-probe-record-lui-per-eight-bytes` has the uninitialised half from one match.

The source change, and the measured result before and after (scores, the judge used):

m2c reads the later accesses of a shared `lui` as the first symbol again. In an N64 racing game 49 open functions had a
draft that was wrong that way. 26 of them reached judge score 0 from a draft with each access given its own address
back; where the target shared the `lui`, the pair or record was defined in the unit (the 8-byte form).

Failed experiments that would otherwise be repeated:

- keeping the globals `extern` and changing statement order or types: the extra `lui` stays;
- an array subscript (`D[0]`, `D[1]`) or a byte pointer in place of a member of the defined record: the `%lo(G+4)` is
  not folded into the store in the cases tried, so use a member (`G.b`).

What is controlled evidence and what is one function:

The four cases of the rule are the controlled snippet. That the assembler goes by the alignment of the symbol or its
section is a hypothesis. The 16-byte form has not been needed for an exact match yet.
