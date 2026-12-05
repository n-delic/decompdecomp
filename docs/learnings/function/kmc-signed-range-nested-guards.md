---
title: KMC GCC keeps both signed range branches with nested guards
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O1 -g
evidence: observation
date: 2026-12-05
---

An N64 linked-record loop emits display commands only for values below a
signed upper bound and at or above a signed lower bound. The target checks
the bounds separately before the packet-writing body. The saved source at
linked score 225 used a compound condition and an extra packet-cursor
declaration in an inner branch.

The exact source stages each signed bound in its own zero-trip for-loop
initializer, then assigns one packet cursor before entering the record loop.
The assignments execute once. The inner body uses the same cursor and preserves
its packet order. An earlier packet write uses the existing command constant
local. With the staged bounds, the compound condition folded to a different
machine condition. Spelling the same ordered comparisons as nested guards
retained both target branches. The app verified score 0 under the existing
compiler profile.

The isolated linked replay held the rest of the exact source fixed. Replacing
the nested conditions with a conjunction scored 675. The compiler emitted
an exclusive OR and a boolean AND and lost the second branch-likely.
Restoring the nested conditions reproduced score 0. In a separate control,
plain assignments for the signed bounds also scored 0. The empty loops
were unnecessary once the conditions were split. The Rust repair offers
the split when the input already has the range comparison and the target
tests the same signed value with two separate branches.
