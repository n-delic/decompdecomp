---
title: SN GCC reallocates two saved registers around a second probe
kind: function
compiler: sn-n64-272-0001-as0004 -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-05
---

An N64 routine prepares arguments for a second probe when a signed
object field is positive. It calls an existing helper, shifts the
result right and passes it to the probe. The saved function scored
170. The archived alternate assembler baseline scored 250, with
50 register differences and the two saved-register roles exchanged.

Enclosing only the second probe's helper-result assignment in two
nested one-shot scopes restored the target roles. A single scope
tied the 250 baseline in the matcher’s control. The helper is
still called once on the same path, and both probes retain the
same arguments. The app verified score 0 under the alternate
profile and applied it for this function.

Four caller declarations were reconciled with the matched helpers'
return and parameter types. The scopes affect register allocation
at this site. The depth required remains a case-specific compiler
observation.
