---
title: Group stack argument records and hoist the matrix bases
kind: finding
compiler: SN64 GCC 2.7.2 (sn-n64-272-0001) -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-11
---

A 423-instruction N64 display-list builder sets up matrices and position,
rotation and scale vectors before drawing each visible object. The draft
declared some consecutive stack fields as independent locals, then passed
the first field's address to a callee expecting a record. It also added
byte offsets to word pointers.

Existing loop inlining reduced the saved score from 4700 to 3229. After
fixing the table strides and widths, the source with separate locals
scored 1929. The target passes four separate blocks at stack offsets
0x10, 0x50, 0x58 and 0x60. Making each block a separate aggregate scored
90. The first record has a 20-byte matrix prefix followed by three
words. The next two records each contain three halfwords and the last
contains three words. The Rust `stack_argument_records` repair uses
the target's stack address and store widths to generate the four
groupings together.

The last two calls needed a relocated table base loaded into `$t0`,
then the offset in `$s0` added as the first operand. Hoisting each
of the constant bases before the loop went from 90 to 10. GCC's
local-allocation RTL tagged both with `REG_EQUIV`. Reload materialized
them in `$t0` immediately before the calls. Neither direct pointer sums
nor changing the order inside an ordinary pointer sum got the last
two instructions.

Adding the offset before the base as unsigned words, then casting to
the callee's pointer type, scored 0. The Rust `matrix_call_relocated_base`
repair uses `(void *)((u32)offset + (u32)base)` to express that form.
The app's first recorded exact candidate used the alternate
pointer-typed operand spelling. The unsigned variant independently
produced the same linked bytes under the original compiler profile.

An initial staged frame with volatile clip fields scored 730. Separate
typed/integer sums, start-of-block temporary variables assigned the full
address, and the same base variable reassigned between the two calls
all failed to reproduce the target. The compiler dumps and measured
scores describe one function. The Rust tests use small made-up records
and call sites to test the source transformations.
