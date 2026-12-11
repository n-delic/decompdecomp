---
title: A shared switch store can hide independently compiled call tails
kind: finding
compiler: SN GCC 2.7.2 (sn-n64-272-0001 / sn-n64-272-0001-as0004), -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-11
---

In an 892-instruction N64 menu routine, a switch case selected one of several
transition calls. Multiple paths used a common state assignment, then left the
switch. A decompiler draft sent those paths to a label in another arm. At
`-O1`, GCC shared two call sequences whose only changed argument was a command
constant. This also moved three addresses in the linked jump table.

Giving incoming arms their own copy of the state assignment and an explicit
`break` recovered much of the duplicated code. The Rust proposal verified
the source and destination were within the same switch and checked that every
textual goto predecessor was present in its parsed control flow. Its unit tests
use made-up functions and include a nested-loop rejection and a labeled if arm
whose predecessor the parser does not see.

| Source | Default assembler | Alternate assembler |
| --- | ---: | ---: |
| Parent with braces around the labeled arm | 5560 | 3770 |
| Rust proposal with per-arm assignment and break | 4190 | 2400 |
| Manual layout with explicit case exits and separate call arms | 3040 | 1250 |

Bracing the labeled arm kept the exact parent's score with both assemblers.
The linked function and original jump table were compared using the local ROM
judge. A follow-up source edit captured the first access to a byte-valued mode
in a named local and evaluated the later access independently. GCC then emitted
both loads and the table's nine entries resolved to their original addresses.
The regression covers when the Rust proposal can safely be generated. These
compile scores came from one real function.
