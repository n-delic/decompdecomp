---
title: SN GCC 2.7.2 schedules T ahead of deferred blue-alpha and depth stores
kind: finding
compiler: SN GCC 2.7.2 (sn-n64-272-0001) -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-16
---

A native vertex path stored red-green, blue-alpha, depth, and T. The T coordinate and depth had both been captured in local scalars. Moving the T write before the blue-alpha calculation and depth write aligned the blue-alpha store with the target instruction. The depth capture stayed at its original location.

The isolated linked score improved from 50,892 to 50,882. Both candidates emitted 11,814 instructions and used a 0x1c8-byte stack frame.

The Rust `advance_vertex_t_before_deferred_color` repair offers the reorder when the stores use different fields of a recognized vertex record and their inputs are independent scalar locals.
