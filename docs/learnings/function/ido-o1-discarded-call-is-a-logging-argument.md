---
title: IDO -O1: a discarded call before a logging call was one of its arguments
kind: function
compiler: ido-5.3 -O1 -mips1 -G 0
evidence: verified
date: 2026-12-21
---

What the function looked like and the exact compiler and flags: a 120-instruction N64 file loader (IDO 5.3
`-O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul`, the project's own profile, unchanged). After the
allocation `sp3C = alloc(size(D, arg0));` the target calls `size(D, arg0)` twice more in a row and then `now()` once,
keeping the results in `$s2`, `$s1` and `$s0`, and passes them to one printf-style logging call as
`a2 = $s2, a3 = $s1, 0x10($sp) = sp3C, 0x14($sp) = $s0`. Read the target's moves into the argument registers, not the
draft: m2c had written a discarded statement `size(D, arg0);` and the logging call as
`log(D_a, D_b, size(D, arg0), now(), sp3C, now());` (one call too many, and the fourth argument a guess).

The source change, and the measured result before and after (app judge): the discarded statement moved into the
logging call in place of the first `now()`:
`log(D_a, D_b, size(D, arg0), size(D, arg0), sp3C, now());` (250 -> 0, byte-identical). IDO evaluates a call's call
arguments left to right and keeps each result in a saved register until the call, so the order of the `jal`s and
the saved registers they land in (`$s2`, `$s1`, `$s0`, the last result in the lowest) give the argument order.

decomp-repair `discarded_call_argument_fold` proposes it: for a discarded call statement followed in the same block by
a call with call-expression arguments, the statement written in place of, and inserted before, each such argument.
No family in the library at the time produced the child (all 97 proposals on the saved best were checked).

Failed experiments that would otherwise be repeated (earlier agents, all worse than 250): the discarded call removed
(450); an extra `now()` added after the logging call (450); the third result staged in a temporary first (883, the
frame shrinks to 0x38 because nothing stays in `$s2`); temporaries, `volatile` or unused forms (377 and more);
changing the logging callee's arity (worse).

What is controlled evidence and what is one function: one function, judged in the app. The register reading (later
call arguments in lower saved registers) is an observation from this target, not from IDO's source.
