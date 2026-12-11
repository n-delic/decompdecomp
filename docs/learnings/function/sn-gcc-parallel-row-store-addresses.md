---
title: SN GCC stages parallel row stores and reuses the final index
kind: function
compiler: SN GCC 2.8.1 (sn-n64-281) -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: controlled
date: 2026-12-11
---

A 107-instruction N64 routine updated corresponding rows in parallel byte
arrays from the same scaled index. It then passed a byte read from a
nearby global record to another routine.

The previous saved source scored 4825 under KMC GCC 2.7.2
(`gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2`). It used two local address
aliases without a reaching assignment on one path. The SN comparison
starts from a faithful version with the original global array names.

| Source on the fixed SN GCC profile | Isolated ROM judge score |
| --- | ---: |
| Direct array names in the field-store macro | 4850 |
| One byte pointer local used to stage successive row addresses | 370 |
| Adjacent byte read expressed relative to its declared record base | 20 |
| Last store in each arm adds the final array base into the dead scaled index | 0 |

Opening the one-shot initializer fences alone kept the faithful baseline
at 4850. The byte read scored 20 with both the field macro and an explicit
byte dereference. Staging the last address in each arm as a separate
pointer left the score at 20. Reusing the dead scaled index matched the
target's operand assignment. The example uses fictional names and offsets.

```c
row = first + scaled;
*(s32 *)(row + 12) = 1;
scaled += (s32) last;
*(s32 *)((char *) scaled + 12) = 0;
```

The comparisons keep the compiler, flags and target fixed. The compiler
passes responsible for the changed allocation remain unverified.
