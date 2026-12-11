---
title: SN GCC 2.7.2 backedge layout and masked table address staging
kind: finding
compiler: SN GCC 2.7.2 (sn-n64-272-0001 / sn-n64-272-0001-as0004), -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-11
---

An 877-instruction N64 display-list routine loops over two models in one
switch case. The original forms the model table's relocated byte address in the
body. With a structured loop, GCC 2.7.2 moved the table address into the
preheader and emitted an extra `addiu` to finish the address. Scalar, array,
const-qualified, and unsigned integer address spellings all retained the
hoist.

The explicit tail backedge retains the counter initialization, increment,
mask, and stop condition. It leaves the address calculation inside the body.
Moving the local transform macro to file scope, keeping its expansion the
same, made the control flow visible to the existing Rust `loop_goto_form`
repair. The normalized structured loop still scored 2028 under `as0004`.
The generated tail-tested child scored 1833 on a replay, the same score as the
manual backedge. The active-profile manual change went from 5923 to 5728.

A separate source change reused the actual case-entry masked index for the
mode guard and model-byte address. That took the candidate to 1598 under
`as0004` and 5493 under the active profile. Moving the actual volatile offset
snapshot between the original zero rotation stores and the first angle-table
read took it to 1348 and 5243 respectively.

Capturing the original masked index's last consumer before the case remask
can improve the allocator even when the total worsens. In one later variant,
the outer word counter and paired mask both reached their target registers,
removing 19 net register differences while moving three address arithmetic
instructions too early. Use instruction ordering and the register allocation
dump to distinguish this change from a spurious score tie.

These are linked judge observations on one function. The repair itself
already has compiler-independent control-flow coverage.
