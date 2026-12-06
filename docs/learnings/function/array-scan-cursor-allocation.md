---
title: array scan cursor allocation
kind: function
compiler: SN64 GCC 2.8.1 (sn-n64-281) -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp32
evidence: verified
date: 2026-11-30
---

A 1,585-instruction N64 collision scan scored 10 under this profile. Two
instructions differed: the target loaded a global object pointer into `$a0`
and used it for a constant float store. The candidate used `$v0` for both.
The function's previous `-mfp64` profile had a saved score of 9,660. The
existing float-constant loop pin repair improved that profile's saved score
to 7,000, without closing the diagnostic score of 10 under `-mfp32`.

An earlier four-element minimum scan used the index to read a local array
and a second variable to remember the selected index. Keeping the same
counter and condition, walking the array with an explicit pointer, and
reassigning that pointer from the global just before the float store reached
0 in the linked judge. The scan dereferences the pointer only while it
points into the array. The later store casts it back to the original record
pointer before dereferencing it. GCC's allocation dump shows the cursor in
`$a0` both in the scan and in the store. The live app reverified the exact
compiler trial and applied `-mfp32` to this function. The existing one-shot
scope around the store remains scheduling scaffolding. The source also
inherits a potentially uninitialized local read from the saved candidate.
The target reads that stack slot before any write on paths that reach the
read without first visiting the assigning arm.

Up to sixteen nested scopes around the store still scored 10. Staging the
pointer and float independently, pointing directly at the float field, and
most qualifier changes also scored 10 or worse. Reusing a table base from
an earlier block moved the store to `$a1` and changed other registers.
Reusing the cursor from a different array scan scored 1,049. The exact
cursor without the existing one-shot scope scored 510.

This is a verified match for one function. The Rust repair
`array_scan_cursor_reuse` proposes the combined rewrite for a bounded
minimum scan and a later store with the corresponding register and symbol
in the target assembly.
