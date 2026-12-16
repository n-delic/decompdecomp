---
title: SN GCC 2.7.2 schedules a texture store fed by a local halfword record
kind: finding
compiler: SN GCC 2.7.2 (sn-n64-272-0001) -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-16
---

A native vertex path took its T coordinate from the unsigned halfword member of a local record and its S coordinate from a scalar local. The target stored S before T. The source wrote T first.

Moving the S assignment before the T assignment changed only their scheduling. The T store used the target instruction, and the S store reached the target field with a different register. The linked score improved from 50,982 to 50,967. Both candidates emitted 11,814 instructions and used a 0x1c8-byte stack frame.

The Rust `reorder_vertex_texture_halfwords` family now offers this order for independent scalar and local unsigned halfword record inputs. The rule checks that the record and scalar addresses cannot escape and that the stores target distinct fields of the same vertex.
