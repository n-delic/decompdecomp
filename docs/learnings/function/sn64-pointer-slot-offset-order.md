---
title: SN64 stages a pointer-table byte offset before advancing its index
kind: function
compiler: SN64 GCC 2.8.1
evidence: observation
date: 2026-12-11
---

An N64 function passes a record address to a helper and returns that
same pointer after appending it to a table. The target reloads the
table count once after the helper. It scales the old count by four,
increments the local count, forms the destination address, stores the
record pointer, then writes back the incremented count.

All four controls use the recovered pointer return and read the count
once after the helper. They were judged with
`-G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64 -fno-schedule-insns`.

| Source shape | Score |
| --- | ---: |
| Take the indexed slot address before advancing the index | 60 |
| Save the old index, advance it, then take the indexed slot address | 165 |
| Stage a word-sized byte offset, then advance the index and form the slot | 0 |
| Same byte offset from the address of the whole array | 0 |

Use the whole array's address for the byte conversion. With the
original in-bounds access and the observed 32-bit pointer layout,
the four-byte offset selects the same pointer slot and fits the
unsigned word. Only an unescaped local increment moves. The table
store and global count write keep their original order.
