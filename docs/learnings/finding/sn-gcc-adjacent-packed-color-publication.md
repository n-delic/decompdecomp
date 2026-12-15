---
title: exchange complete scopes for adjacent packed vertex colors
kind: finding
compiler: SN Systems GCC 2.7.2 (as0001), -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-15
---

A native quad renderer published blue/alpha and red/green to distinct
halfword fields. Each store used a short block with its own packed
high-byte calculation. Moving the red/green block before the
blue/alpha block kept the arithmetic inside its original scope.
The operands were private nonvolatile values with no dependence on
either store.

In one arm the linked score improved from 54,619 to 54,449. The
frame remained 0x1C8 and the compiler emitted 11,810 instructions.
Applying the same placement to a neighboring arm scored 54,809.

The repair recognizes both orders. A synthetic fixture verifies that
the complete scopes move together and that volatile or escaping
operands prevent the rewrite. The linked scores are observations
on one N64 renderer.
