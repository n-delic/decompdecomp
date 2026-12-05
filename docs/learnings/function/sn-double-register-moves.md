---
title: Retain double-precision moves and the final addition's operand order
kind: function
compiler: SN GCC 2.7.2 as0004
evidence: controlled
date: 2026-12-05
---

A 121-instruction N64 time calculation converted two 64-bit integer-derived values to doubles. In each high-range branch it converted a nonnegative half-value and doubled it. The target copied each conversion result into a different floating-point register before doubling, then added the final double operands in a specific register order.

The original saved source scored 375 under `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O1 -g`. An archived `sn-n64-272-0001-as0004 -G0 -mips3 -O1 -mgas -meb -mhard-float` trial scored 215 and lacked both `mov.d` instructions. Disabling peepholes or both CSE jump extensions retained 215. A later trial used `sn-n64-272-0001-as0004 -G0 -mips3 -O1 -g` and scored 5. It added an assignment before each doubling that scaled the converted half-value by 2⁻³² and cast it to an unsigned word. The assignments went to a local later overwritten before use, and both moves appeared. That comparison includes a flag change.

At the same `-G0 -mips3 -O1 -g` profile, the exact trial put the final sum in its own double local and staged the operands in target order. Between assigning and passing the sum it added another overwritten conversion, scaling the completed first double by 2⁻⁶⁴ before casting it to an unsigned word. The linked score went from 5 to 0. The only prior difference was that the final `add.d` read the two input registers in reverse order. The half-values and completed first operand came from unsigned integer data and stayed within range after scaling. The casts emitted no conversion instructions in the exact output. Their effect on compiler allocation is a hypothesis, and the casts remain source scaffolding for this case.
