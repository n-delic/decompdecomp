---
title: SN64 schedules two signed remainders around a three-byte aggregate copy
kind: function
compiler: SN64 GCC 2.8.1
evidence: observation
date: 2026-12-11
---

An N64 formatter copies a default three-byte suffix, computes signed
remainders by 100 and 10, and selects an ordinal suffix. The target
materializes both multiplication constants and starts the first
multiply before loading the suffix. It loads and stores three signed
bytes, then finishes the remainder calculations.

The controls keep the target's suffix cases. They were linked with
`-G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64`.

| Source shape | Score |
| --- | ---: |
| Three byte assignments, then both remainders | 1395 |
| Both remainders, then three byte assignments | 1395 |
| One three-byte aggregate assignment, then both remainders | 120 |
| Move only the remainder by 100 before the aggregate assignment | 120 |
| Move only the remainder by 10 before the aggregate assignment | 665 |
| Both remainders, then one aggregate assignment | 0 |

The positive divisors are nonzero and neither can trigger signed
division overflow even at the minimum signed input. The two results
are ordinary locals and moving their assignments leaves the copy's
memory accesses in order. Use this scheduling shape after the
aggregate type is established. The target's suffix cases and external
object type need their own evidence.
