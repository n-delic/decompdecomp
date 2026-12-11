---
title: SN GCC 2.7.2 signed quotient width and COP1 stack saves
kind: function
compiler: SN GCC 2.7.2 (sn-n64-272-0001 / sn-n64-272-0001-as0004), -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-11
---

An 844-instruction N64 text renderer saved and restored three callee-saved
floating-point register pairs with `sdc1` and `ldc1`. The two compiler packs
used byte-identical `cc1` executables, but their assemblers encoded the
floating-point stack accesses differently under the same flags. The original
candidate scored 2725 on the active profile and 615 on `as0004`.

The useful final source steps were:

| Source change | Active profile | as0004 |
| --- | ---: | ---: |
| Best after the signed-direction and rectangle lifetime changes | 2195 | 85 |
| Share the signed quotient's final shift in a static inline helper | 2185 | 75 |
| Use a read-only view of the one scale load and define the command constant before it | 2115 | 15 |
| Put the byte reload in the word-sized result carrier, pass that carrier to a signed word formal, and use a separate signed word comparison local | 2100 | 0 |

The scale retains its original external type and address. The cast qualifies
only this read. The last quotient edit retains the unsigned byte reload,
separates its signed comparison from the biased result, and preserves both
paths through the common arithmetic shift. The compare local is initialized
from the signed formal. The allocator then keeps the loaded value and the
branch in one register and the delay-slot copy and shifted result in another.

A narrow formal reversed the registers in the reload and compare and reversed
the copy in the delay slot. An explicit byte cast on the comparison restored
the copy direction but inserted an extra mask before the branch. Reusing the
result variable with a halfword helper moved the copy before the branch and put
the shift into the delay slot. Float-register-width flags did not account for
the assembler difference.

The local ROM judge and an independent app compiler trial both reached
score 0 with the same source, flags, and alternate assembler. The app saved
the exact pair as a per-function compiler profile and the linked diff
confirmed all 844 instructions. The register effects above are observations
for this function. Reusable repairs for earlier steps are covered by the
controlled floating-operand, shared-shift, and typed-cursor regressions.
