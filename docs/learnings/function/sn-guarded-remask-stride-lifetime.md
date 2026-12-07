---
title: Sinking a byte remask and inlining a record stride in SN GCC
kind: function
compiler: SN GCC 2.7.2 (sn-n64-272-0001-as0004) -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-05
---

A 657-instruction record updater had two guarded floating updates before a wider
state dispatch. The saved source scored 1835 with the 0001 assembler. Replaying that
source with the 0004 assembler and the same SN GCC compiler flags scored 35, with
only seven register differences.

The first edit consolidated two equivalent low-byte masks of a by-value argument
into one cast after the second guard. The argument is unchanged through that region
and neither guarded update reads the remask local before the join. This recovered
the target remask register in both delay slots and scored 15.

The second edit removed two assignments of the four-times-index scratch. The first
assignment is overwritten before any read. The second feeds one address expression
before the scratch is reused. Writing the low-byte index's left shift directly at
that use preserves the stride calculation. The index is in `[0, 255]`, so shifting it
left two bits is defined. Together these edits scored 0 in the isolated linked judge
and the running app. The compiler profile was saved for that function.

An independent replay measured the stride edit alone at 220. Reverting the declaration
order adjustment in the exact source still scored 0. These controls show the remask
and stride edits are coupled in this case. The evidence supports their composition
only where the argument remains unchanged and the scratch has the same overwrite
and use pattern. The next assignment and unrelated scratch uses stay in place.
