---
title: Stage a signed right-shift count before the loop
kind: finding
compiler: SN N64 GCC 2.8.1
evidence: observation
date: 2026-12-01
---

A 516-instruction N64 particle renderer stores the shifted result of a
signed product in four unsigned-byte vertex fields. With an immediate
count, `a = product >> 8` compiled to a logical right shift.
`a = (product >> 8) & 255` produced the target's arithmetic right shift
and an extra byte mask.

Assign `shiftCount = 8` to a plain signed local before the particle
loop, then use `a = product >> shiftCount` in the loop. The compiler's
combine dump retained an arithmetic right shift with a register count.
The global allocation dump showed the count replaced with immediate
8. The final arithmetic right shift used that immediate, and no
instruction loaded the count or masked the byte. A wide consumer
would observe the mask's removal, so the rewrite requires unsigned-byte
uses or explicit byte conversions at the consumers.

The running ROM judge improved from 532 to 432 with `sn-n64-281` and
`-G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64`.
Replacing `-mfp64` with `-mfp32` improved the diagnostic score from
232 to 132 and aligned the entire vertex loop. The Rust library rule
also achieved 132 with explicit byte casts. Standalone probes sometimes
retained a register count, so this is a measured improvement with the
given source and flags. See decomp-repair pull request #2440.
