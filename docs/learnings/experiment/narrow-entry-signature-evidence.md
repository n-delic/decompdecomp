---
title: A wide local alone did not reproduce incoming-register reuse
kind: experiment
compiler: SN GCC 2.7.2 sn-n64-272-0001 -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: controlled
date: 2026-12-05
---

In a 23-instruction N64 predicate, the target copied the incoming word to a second argument
register and later reused the original incoming register for a global reload. It masked the
first arithmetic check to 16 bits and explicitly sign-extended the saved input for a second
comparison.

The saved source declared a signed halfword parameter and scored 230. A manual candidate
declared a signed word parameter, copied it to a signed halfword local for the original input uses,
and reused the word parameter's name for the second global load. It also staged the first global
load and reused that local for the second comparison constant. The combined candidate scored 0
in the isolated linked judge, and the running app recorded the match.

Five controlled probes retained the signed halfword signature and varied wide local staging,
a separate saved short, and the comparison locals. Four scored 230 and compiled to the same
instructions as the saved source. The probe that widened a copy of the halfword parameter and
narrowed it again into a separate local scored 300.

The only direct caller found explicitly sign-extended the argument and had no confirmed C
declaration. The instruction evidence establishes the predicate's low-halfword semantics but
does not establish a signed word parameter type. This is evidence for one matched function.
