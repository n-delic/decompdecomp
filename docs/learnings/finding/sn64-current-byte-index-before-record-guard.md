---
title: A record guard reads the current table index before advancing
kind: finding
compiler: SN64 GCC 2.8.1 -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: verified
date: 2026-12-12
---

A 23-instruction predicate walked a byte table and returned zero if any
selected record had a nonzero flag. The target initialized the index to
zero, loaded the table byte with `lbu`, multiplied it by the byte stride
0x5c, and loaded the flag at record offset 0x28. The increment sat in the
delay slot of the branch following the flag load. On the early return
path the machine incremented the register too, but that value was dead.

The app judge went from 170 to an exact match with a source loop that
read the current index, formed the record pointer as a byte address,
tested its flag, and incremented the local index on the continuation
path. The exact edit also removed dead locals and used one address
expression. An independently matched sibling used the same unsigned byte
load, stride, and flag offset.

This corrected the selected record. With a one-entry bound the earlier
preincrement source read entry one, whereas the target read entry zero.
A generic increment-placement rewrite cannot infer the intended entry
or the bounds and effective types of the two objects from this syntax.
