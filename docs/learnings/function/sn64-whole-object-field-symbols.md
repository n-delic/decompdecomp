---
title: SN64 uses record bases when field symbols are modeled as members
kind: function
compiler: SN64 GCC 2.8.1
evidence: observation
date: 2026-12-11
---

An N64 routine passes two global record addresses to helpers. The
target loads a 32-bit member at offset 8 from a base held across a
helper call. It stores a 32-bit member at offset 4 through the other
base before passing that address to a helper. Neighboring routines
independently corroborate both base-relative member offsets.

The original draft modeled the members as separate external symbols.
The faithful controls declare both whole records and access the members
at their observed offsets. The read stays after the first helper call
in every control.

All scores use SN64 GCC 2.8.1 with
`-G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64`.

| Source shape | Score |
| --- | ---: |
| Flat external field symbols | 515 |
| Typed records and direct member expressions | 0 |
| Local base for the read record only | 0 |
| Local base for the store record only | 0 |
| Both local bases at first use | 0 |
| Both local bases before the first helper call | 972 |

The typed direct control establishes that the explicit pointer locals
are optional on this profile. Grouping flat symbols into members requires
evidence of common object identity and sufficient extent for each access.
The existing declarations and neighboring addresses alone cannot
establish those facts.
