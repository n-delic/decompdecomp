---
title: Numeric register reservation in an SN GCC timer conversion
kind: function
compiler: SN GCC 2.7.2 (sn-n64-272-0001-as0004) -G0 -mips3 -O1 -g -ffixed-44
evidence: verified
date: 2026-12-05
---

A 111-instruction timer update converts three unsigned doublewords to double, scales the
first, subtracts the other two, and calls a helper to convert the result back to an integer.
The saved source expanded two conversions by hand and scored 180 under its assigned profile.
An archived source with direct unsigned casts scored 20 using the 0004 assembler with the
0001 compiler and `-G0 -mips3 -O1 -g`. The four remaining register rows used `$f12` for the
first conversion's copy and doubling, then as the scale multiplication's input. The target
used `$f2` at those sites.

The unchanged archived source scored 0 in the isolated linked judge after adding
`-ffixed-44`. The app independently verified and saved that exact source and flags for the
function. In the compiler's hard-register numbering, 44 maps to `$f12`. The target's final
helper still received its argument in `$f12` in the exact build.

The baseline allocation dump gives the first conversion pseudo a preference for `$f12`.
In the RTL, it dies at the multiplication that defines the accumulator, which is later
moved to the FP argument register. GCC's global allocator explicitly propagates preferences
across such nonconflicting deaths. This explains how a call-site register can influence
an unrelated earlier calculation.

The named `-ffixed-f12` and `-ffixed-f13` flags, alone and together, left the score at 20.
The same plateau held for most local-lifetime and expression spellings. Replacing the final
conversion helper with a native cast scored 670. Reserving numeric register 44 is a
controlled result for this function. There is no evidence for adding the flag to a compiler
profile shared with other functions.
