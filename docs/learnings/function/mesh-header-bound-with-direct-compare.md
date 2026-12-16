---
title: Reuse the mesh header bound with a direct comparison
kind: function
compiler: sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-16
---

An N64 mesh renderer culls a face using its minimum and maximum vertex depths. One switch arm stores the comparison of the current maximum and the third depth in a temporary. It recomputes the temporary when the first two depths exchange their minimum and maximum roles, then reads the comparison once.

Remove both assignments to the comparison temporary and test the current maximum directly where the temporary was read. The comparison inputs are ordinary signed locals. Reuse the existing mesh header union member to carry the raw minimum in that arm. The header pointer's lifetime has ended, and the scaled minimum still has its own local.

With the app's isolated linker and judge, applying the direct comparison alone scored 51,152 from a starting score of 51,077. Combining it with the raw bound reuse scored 51,067. The compiler kept the same frame size. This is a measured register-allocation interaction in one function.

The decomp-repair family `reuse_mesh_header_bound_with_direct_compare` offers the combined child alongside the existing reuse candidates. It requires that the comparison temporary have no other reads or writes and that the compare operands be function-scope signed locals.
