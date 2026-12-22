---
title: A dot product's third element held in a local, ahead of the mass sum before it (KMC GCC 2.7.2 -g)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

An N64 rigid-body impulse function (165 instructions). After the calls, the target loads the third element of a stack
vector, then two masses through two pointers, then the third element of the other vector (`lwc1 $ft1, 0x58($sp)` ..
`lwc1 $fs1, 8($s4)` .. `lwc1 $fv0, 8($s5)` .. `lwc1 $fv1, 8($s2)`), with a multiply nop after the `add.s`.

The source change, and the measured result before and after (scores, the judge used):

The app's standalone judge. The saved best scored 300; the same C with `-g` 140; `-g` with the negation embedded in the
call statement that first uses it (library family `embedded_assign_first_use`) 40. Then
`held = a[2]; m = P + Q; s = (a[0] * b[0]) + (a[1] * b[1]) + (held * b[2]);` in place of
`m = P + Q; s = .. + (a[2] * b[2]);` was exact (0, applied for this function). Now the decomp-repair rule
`float_third_term_load_before_pair_sum`.

Failed experiments that would otherwise be repeated:

The dot written before the mass sum (300: the registers of every term move), struct-member masses, an inline dot
helper, V3 record views and `m += Q;` splits (45 at best without the held element; 20 with `m = P; ..; m += Q;`,
where only the two loads stay swapped). The held element alone, with the second mass read into a scaffold local first,
is 50.

What is controlled evidence and what is one function:

One function. That sched.c orders the equal-priority loads by source position is an inference from its
`--sched-verbose` notes.
