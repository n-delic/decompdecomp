---
title: SN GCC 2.7.2 responds to opening two opacity assignment scopes together
kind: finding
compiler: SN GCC 2.7.2 (sn-n64-272-0001) -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-13
---

Two paths in a Nintendo 64 renderer assign a lookup result to the same opacity local inside single-iteration loops. The native path wraps one assignment. The projected path wraps a nested block that declares the table pointer and index before the assignment.

Replacing the two loops with ordinary blocks preserves the local declarations and their scope. Opening the native scope alone raised the private linked score from 67,829 to 67,924. Opening the projected scope alone raised it to 67,859. Opening both produced 67,789, and the app judge saved the corresponding improvement from 68,009 to 67,969.

The two source changes affect one renderer compiled under the same profile. The linked comparisons show an interaction across paths. The responsible compiler pass remains unresolved.
