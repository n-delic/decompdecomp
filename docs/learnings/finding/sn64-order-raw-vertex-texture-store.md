---
title: SN GCC 2.7.2 schedules a raw texture-coordinate store with a named field
kind: finding
compiler: SN GCC 2.7.2 (sn-n64-272-0001) -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-16
---

A native vertex path wrote the T halfword by name and the S halfword through byte offset 8 of the same vertex pointer. Moving the S assignment before the T assignment reproduced the target order. The T store matched its target instruction, and the S store used the target field with a different register.

The isolated linked score improved from 50,952 to 50,892. Both candidates emitted 11,814 instructions and used a 0x1c8-byte stack frame.

The Rust `reorder_vertex_texture_halfwords` family verifies the record layout and checks that the offset and named field select different coordinates. Both inputs must come from scalar locals whose addresses cannot escape.
