---
title: ido redundant byte masks number temporaries
kind: finding
compiler: IDO 7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-07
---

The rule, and which pass or input decides it:

In a leaf that stores a `u8` stack parameter (`lbu $tN, 0x13($sp)`), the target used `$t1` where plain C gives `$t6`
(a constant 5-register shift of every later temporary). Five redundant `& 0xFF` masks on that parameter,
`((((arg4 & 0xFF) & 0xFF) & 0xFF) & 0xFF) & 0xFF`, each consume a temporary number before optimisation removes them, so
the load lands in `$t1`. Two 26- and 18-instruction N64 setters that store the same five parallel tables match only
this way (the second was already matched with the same masks). One mask or `(u8)` casts (any number) do not shift.

The evidence (controlled, or which functions):

Same source with 5 masks: 0 (app judge); with 1 mask, none, or five `(u8)` casts: 35. This is scaffolding in the
sense of the match-function skill (a plausible origin is a macro that masks its argument several times), reported
as such.
