---
title: A direct scan bound lets SN GCC reuse the radius register
kind: function
compiler: SN64 GCC 2.7.2 build 0001
evidence: verified
date: 2026-12-11
---

A 686-instruction N64 collision scan matches under
`sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float`.
The closest starting diagnostic scored 460. It copied the outer index into an inner index
at the shared scan entry, where CSE substituted the still-live outer index into the first
comparison. The remaining copy occupied the branch delay slot. The target used the inner
index in the comparison and placed the first address shift in the delay slot.

Initialize the inner index along each of the two existing paths into the guard (205).
Use the actual end bound in the entry and latch comparisons, removing its one-use copy
(90). Reuse the inner-index local for the later collision result, which either helper
defines after the scan has finished (65). Reuse the radius local for the later end bound
once the radius phase is over (0). Every path defines the bound before use. Removing
preprocessor aliases in favor of explicit shared locals retained 0. The app judge
verified all 686 linked words and saved the function-only compiler trial.

Advancing the outer index just after capturing the inner index scored 615. It fixed the
guard's inputs and moved four cursor updates before the guard. Reusing the radius for
a short-lived bound that was still copied before the scan scored 490. In that variant
the merged pseudo was allocated to a1 and still conflicted with the steep-slope denominator.
In the 65 witness, the direct bound spans the inner scan. Its conflicts rule out both
a1 and a2, as well as temporaries already occupied by the scan. With the radius and direct
bound in one local, the linked code places both in t3 and gives a2 to the denominator.

The scores describe one function and one compiler recipe. The intermediate allocation
traces explain why the change requires a direct bound in this case.
