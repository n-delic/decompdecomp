---
title: SN GCC allocation after a dead entry parameter reset
kind: function
compiler: SN GCC 2.8.1 (sn-n64-281) -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: controlled
date: 2026-12-11
---

A 57-instruction recursive N64 routine copies incoming words into
callee-saved registers. On the recursive path, the target shifts
the returned word left and then arithmetically right by 16 bits.
The draft instead declared an unsigned-byte result and truncated
the recursive call to that width. Both observed external direct call
sites consume the whole return register. These observations support
the signed-halfword interpretation but leave the public C prototype
and any indirect callers to independent review.

Once the return declaration and recursive expression were corrected,
isolating the entry edits gave these linked ROM-judge results.

| Source shape | Score |
| --- | ---: |
| Saved draft under the SN profile | 410 |
| Correct the return type and recursive truncation | 110 |
| Drop the first parameter alias from the corrected source | 110 |
| Remove just the dead scratch declaration and store | 110 |
| Remove just the dead input-parameter reset | 0 |
| Remove the reset and the dead scratch | 0 |
| Remove the reset, scratch and parameter aliases | 0 |
| Remove those entry artifacts with the original return declaration | 300 |

The input reset follows an unconditional copy to a distinct local.
The original by-value input has no address escape or later read.
Removing that one store preserves the signature and both parameter
copies. It also restores the target allocation without any other
entry cleanup. The compiler pass responsible remains unverified.
