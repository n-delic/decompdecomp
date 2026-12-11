---
title: SN GCC 2.7.2 combines loop weights across separate consumers
kind: finding
compiler: SN GCC 2.7.2
evidence: observation
date: 2026-12-11
---

In an N64 text drawing routine, the packed direction survived two
glyph-offset calls in separate control-flow arms. The outer entry counter
and a loop-invariant constant used adjacent callee-saved registers. This
case used `sn-n64-272-0001-as0004 -G0 -mips3 -O1 -mgas -meb -mhard-float`.

Wrapping either offset update in a single `do { ... } while (0)` raised
the packed direction from 8 to 9 weighted references at 498 live
instructions. Its priority rose from 0.048 to 0.054 and allocation did not
change. Applying weights at both consumers can add up. Eleven references
give a priority of 0.0663, clearing the outer counter (0.0638) and the
invariant (0.0657). That causes the allocator to give the packed direction
the invariant's register.

With an extra weight on a conditional packet emission that used the real
invariant, the invariant kept `$s6`, the packed direction took `$s7`, and
the entry counter took `$fp`. The exact local ROM judge moved from 615 to
585. Fencing the direction's initial signed extraction also raised the
signed result's priority and displaced the glyph counter. Nesting the same
depth at both offset updates raised the packed direction to 12 references
and jumped past the invariant again.

The reference counts come from the compiler's allocation dump for this
function. The one-shot scopes preserve the original state operations and
allow the compiler's allocation pass to count those uses at a different
loop depth.
