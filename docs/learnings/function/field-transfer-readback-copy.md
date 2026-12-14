---
title: a pending node moved to the current field, read back from the new field (a cse-made copy that survives)
kind: function
compiler: sn-n64-281 -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: verified
date: 2026-12-14
---

What the function looked like: a 42-instruction handler in a bowling game's list-node code (SN GCC 2.8.1 per-function
profile). It unlinks a node, calls a helper, then takes the pending node into the current field and, when there is
one, calls its virtual method. Target: `lw $v0, 0x20($s0); sw $zero, 0x20($s0); addu $v1, $v0, $zero; beqz $v1;
sw $v0, 0x1c($s0)` (the store in the delay slot). The saved best (110) had the same code without the `addu`: the load
went straight to `$v1`.

The source change (app judge, 110 -> 0): `next = o->f20; o->f20 = NULL; o->f1c = next;` written as
`o->f1c = o->f20; o->f20 = NULL; next = o->f1c;`. Moving the field and reading the destination back is what keeps the
copy. decomp-repair `field_transfer_readback` offers exactly this child.

Failed experiments (all 110 unless said): an inline helper returning the field (with and without the store inside),
an inline helper taking the node with the `if` body (125, its own frame), the assignment in the condition, a second
temporary copied into `next` in every order, reading `next` back from the field after a store through a temporary,
`o->f1c = o->f20; next = o->f20; o->f20 = NULL;` (60), `do { } while (0)` around the `if` (no effect).

Hypothesis (not checked in the compiler's source; SN has none): cse rewrites the read-back of the field to the
register it knows holds it and leaves `next` set by a register copy it does not fold away; `next` lives into the `if`
body (where the `$v0` locals local-alloc places first sit) while the loaded value only feeds the store, so the two get
different registers. A matched sibling in the same game (`o->f2c = o->f28; key = o->f28;`) shows the same copy.

Controlled evidence: one function and its matched look-alike; the unmatched sibling with the same field transfer
(0x18 to 0x14) is the next one to try it on.
