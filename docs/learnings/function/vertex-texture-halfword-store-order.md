---
title: Order independent texture halfword stores
kind: function
compiler: SN GCC sn-n64-272-0001
evidence: observation
date: 2026-12-14
---

An N64 renderer writes adjacent `s` and `t` halfwords to an output
vertex from separate scalar locals. Reversing the two writes for the
second vertex of one quad, so the `t` store precedes the `s` store,
changed the placement of those writes and the surrounding reloads.

The live judge and isolated replay improved from 63,611 to 63,601 with
the same 11,783 candidate instructions, using
`sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float`.
Two aligned differences moved from the immediate category to the register
category after their offsets agreed. The function remains open.

Reversing the equivalent pair for the first vertex instead scored 63,621.
Moving that vertex's color writes ahead of its texture writes scored
130,275. This is an observation about one renderer. The order is offered
per adjacent pair, rather than assuming one order works for every vertex.

The `reorder_vertex_texture_halfwords` family restricts the swap to two
distinct texture members of the known nonvolatile vertex record and two
plain, unescaped scalar temporaries.
