---
title: Operand order in a mixed-type vertex coordinate sum
kind: finding
compiler: SN N64 GCC 2.8.1
evidence: observation
date: 2026-12-01
---

A 516-instruction N64 particle renderer adds signed integer offsets to
floating point positions and stores the sums as signed 16-bit vertex
coordinates. Reversing the operands at only the fourth vertex's Y store
changed the allocation of floating point registers and removed three
register differences earlier in the loop.

The running ROM judge's active profile scored 1137 before the edit and
1122 after it with `sn-n64-281 -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300
-mhard-float -mfp64`. Replacing `-mfp64` with `-mfp32` gave diagnostic
scores of 902 and 887. The source change was `offset + position[1]` to
`position[1] + offset`, writing to the same signed 16-bit member.

Combining other operand swaps, changing the loop spelling and moving
independent stores did not improve the result. This is an observation on
one function and two profiles. The specific compiler pass responsible
for the earlier register changes has not been established. The measured
rewrite is in decomp-repair pull request #2436.
