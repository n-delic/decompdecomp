---
title: Forward live entry arguments with the callee prototypes
kind: function
compiler: SN GCC 2.8.1 (sn-n64-281) -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: controlled
date: 2026-12-06
---

Two 18-instruction N64 wrappers take a context, an output pointer and a
count. The branch that writes into the context forwards the count in
`$a2`. The other branch leaves the context in `$a0` and copies the count
from `$a2` to `$a1` in the read call's delay slot. Both machine drafts
omitted these arguments, which left a 5-point difference in each.

The controlled change added both prototypes and filled the missing call
slots from those entry registers. The guard, stores, and control flow
were kept in place. The app's standalone judge reproduced both baselines
at 5 and accepted both repaired sources at 0 with the same profile.

A staged output local with only the read call corrected scored 325. An
inverted branch on one wrapper scored 665. These were earlier explored
variants. The controlled result is the direct comparison of 5 and 0.

The read callee has a matched definition. The write callee's draft
signature is provisional. Its target reads the same three incoming
integer registers declared by that draft, including a read of `$a2`
before any overwrite. The Rust repair uses that evidence for an
unused-result call and requires control-flow evidence for the argument
values at either call. The scores are from the two real wrappers, while
the automated rewrite is also exercised on made-up C and assembly.
