---
title: SN GCC signed byte displacement in callback arguments
kind: function
compiler: SN GCC 2.8.1 (sn-n64-281) -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: controlled
date: 2026-12-11
---

An 85-instruction N64 routine obtains two object pointers through a
table and invokes a callback for each. Each first argument uses the
address of a pointer slot and a signed halfword from the callback's
owner. The draft adds the displacement directly to a `void **` base,
which makes GCC scale it by four. The target adds the sign-extended
halfword directly to the byte address.

The independent source changes cast each base to `s8 *` only at
the callback argument. These linked ROM-judge trials use the same
compiler and flags throughout.

| Source shape | Score |
| --- | ---: |
| Both additions use pointer-slot units | 200 |
| First addition uses byte units | 100 |
| Second addition uses byte units | 100 |
| Both additions use byte units | 0 |

Each cast removed one extra shift by two. The target computes the
first address before loading its callback pointer and puts the
second address addition in the indirect call's delay slot. Both
sites retain the original base's pointer type for the object
load and the signed halfword type for the offset read.

The repair requires the table symbol and slot, owner load, callback
field, and direct signed displacement flow into the argument register
to agree with the target. The casts change the arithmetic units of
the draft to match the linked code. The assembly evidence establishes
those units. The C object and its bounds still come from the surrounding
layout. The measurements cover this one function.
