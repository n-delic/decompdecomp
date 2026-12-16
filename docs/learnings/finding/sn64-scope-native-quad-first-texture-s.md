---
title: SN GCC 2.7.2 allocates a case-local first texture coordinate for native quads
kind: finding
compiler: SN GCC 2.7.2 (sn-n64-272-0001) -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-16
---

Three native quad arms and two triangle arms used one signed halfword for the first vertex's S coordinate. In each arm the packed texture value was decoded before the coordinate store. Giving each quad arm its own local kept the decode points and stores in place. The triangle arms continued to use the original shared halfword.

The linked score improved from 50,882 to 50,852. Both candidates emitted 11,814 instructions and retained a 0x1c8-byte frame. Testing the quad arm locals together mattered because several individual changes tied the baseline.

The Rust `scope_native_quad_first_s` family recognizes the first S write in the native vertex sequence, checks that the assignment dominates the use, and keeps the shared halfword for the other recognized paths.
