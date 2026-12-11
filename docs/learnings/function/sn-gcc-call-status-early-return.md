---
title: SN GCC early constant returns after a status call
kind: function
compiler: SN GCC 2.8.1 (sn-n64-281) -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: controlled
date: 2026-12-11
---

An 11-instruction N64 wrapper calls a helper and maps zero to zero
and every nonzero status to minus one. The target copies the call result
from the return register to the branch register, clears the return
register in the branch delay slot, and writes minus one on fallthrough.
A draft that added four to the nonzero status scored 150. Correcting the
mapping to minus one was a semantic change and raised the SN score to 215.

The initial exact source explicitly copied the status and used early
constant returns. Isolating those changes under both compiler profiles
gave the following linked ROM-judge results.

| Faithful source shape | SN GCC 2.8.1 | KMC GCC 2.7.2 |
| --- | ---: | ---: |
| Default a result local to zero and override it on nonzero | 215 | 600 |
| Copy the status and keep the defaulted local | 215 | 600 |
| Branch on the original status and return the constants directly | 0 | 600 |
| Copy the status and return the constants directly | 0 | 600 |

The KMC trials used `-G0 -mips3 -mgp32 -mfp32 -O2`. The SN branch-only
form generated the copy seen in the target even though the C did not
spell it. Preserve the call and the zero and nonzero return constants
when writing the early returns. The exact compiler pass responsible
for the register choice remains unverified.
