---
title: Exchange scaled mesh depth bounds across switch arms
kind: function
compiler: sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-16
---

Two draw arms in a large N64 mesh renderer have the same depth clamp. Each first computes the raw minimum in a reused union member. One arm keeps the scaled minimum in the union member. The other puts the scaled result in a separate signed local.

Exchange the scaled destinations across the arms. Keep the raw minimum and the right-hand side of each scale assignment where they were. Redirect the subsequent clamp and fog comparisons to each arm's new destination. Both arms initialize the scaled result before reading it, and the pointer that shares the union has already been consumed.

The isolated linked judge scored the original at 51,002. Moving the native arm's scaled result into the union by itself scored 79,654. Moving the projected arm's scaled result into the local by itself scored 55,104. Applying both changes scored 50,982 and kept the same stack frame.

The decomp-repair family `exchange_scaled_mesh_header_bounds` offers the paired edit within one switch. This is an observed interaction between the two live ranges in GCC 2.7.2.
