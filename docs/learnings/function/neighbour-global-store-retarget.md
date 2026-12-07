---
title: neighbour global store retarget
kind: function
compiler: IDO 7.1 -O2 -mips2
evidence: observation
date: 2026-12-07
---

An N64 sprite setup: m2c wrote two byte stores to `D_8024E750`; the target's second `sb` relocates to `D_8024E751`, the next global (150 with both on the first symbol).

Second store written to `D_8024E751` with `extern u8 D_8024E751;` beside the first declaration: 150 -> 100 (family `sibling_symbol_store_retarget`). The last row left is the target's shared `lui $at` for both stores: a second `lui` is emitted for a second symbol. A two-byte array (`D_8024E750[1]`) put the base in a register instead (465) and a struct view was not tried. Not a match.

Still open: needs the form that lets IDO share the address register across two symbols.

One function; the family is verified only to the step it describes.
