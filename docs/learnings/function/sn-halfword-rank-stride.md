---
title: SN GCC odd halfword index and 624-byte store stride
kind: function
compiler: sn-n64-272-0001 -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-05
---

An N64 rank-update loop gets record IDs from a local halfword array.
Two output rows use the scaled ID and its adjacent odd row. The target
loads the odd row's ID as a signed halfword, doubles it, adds one, and
uses a shift/add/shift/subtract/shift chain to compute its 624-byte offset.

Expressing the two local ID addresses in O32 byte units brought the
linked score from 32 to 2. The exact version replaced three small inline
helpers with macros and used explicit unsigned arithmetic for the odd
row's offset. The app verified score 0 under the same profile.

An isolated linked replay kept the explicit ID addresses fixed.
Replacing only the helpers scored 715. Using the shift chain with the
original inline helpers scored 0. Casting the chain result back to
signed 32 bits in the macro version also scored 0. For a signed halfword
ID, the original signed product always fits in a word. The shift chain
computes the same bits deliberately using unsigned arithmetic.

The Rust rewrite recognizes the signed halfword helper and the target's
complete odd-index and symbolic-store sequence. It keeps the original
helper and supplies a signed byte displacement after the unsigned
arithmetic. The generated C independently linked at score 0.
