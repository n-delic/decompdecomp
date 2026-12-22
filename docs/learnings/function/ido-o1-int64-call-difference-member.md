---
title: IDO -O1 spills a 64-bit call result before a cast read, not before a record member read
kind: function
compiler: IDO 5.3 -O1 -mips1 -G 0
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 72-instruction N64 scheduler function, IDO 5.3 `-O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul`, that adds
a call's 64-bit result less a saved start to a 64-bit total. The target uses `$v0`/`$v1` straight after the call
(`sltu $at, $v1, $t3; subu $t5, $v1, $t3`) with the total's address in a compiler temporary at `0x18($sp)` and a 0x20
frame. Every earlier attempt stored the pair to the stack first and had a 0x28 or 0x30 frame.

The source change, and the measured result before and after (scores, the judge used):

The start is read as a record member and the call stays in the expression; no 64-bit or pointer local:

```c
/* 996 */  s64 *t = (s64 *)(p + 0x60); now = osGetTime(); *t += now - *(s64 *)(p + 0x58);
/* 0 */    ((Task *) p)->total += osGetTime() - ((Task *) p)->start;
```

Measured one at a time with `fast_judge.py` (the last form also with the app's `compile_and_diff`):

| total | start | score |
|---|---|---|
| cast, through a pointer local, result in a local | cast | 996 |
| cast, through a pointer local | cast | 1212 |
| cast | cast | 1257 |
| member | cast | 1257 |
| cast | member | 0 |
| member | member | 0 |
| member, result in a local | member | 1996 |

Only the start (the operand read after the call) has to be a member. `s64` and `u64` give the same bytes.
Hypothesis (IDO has no source here): cfe treats the read through a computed, cast pointer as something that may not
be moved past the call, so the call's result is saved first; a member read is a plain offset load.

decomp-repair rule `int64_call_difference_member` takes all the cast forms above, and m2c's `M2C_FIELD` one, to 0 in one
child.

Failed experiments that would otherwise be repeated:

- `total = total + (call() - start)` and `total = (call() - start) + total` with members: 1640 each. It has to be `+=`.
- `prove_chain.py --families all` on the 996 source, before the rule: 222 children, none better.

What is controlled evidence and what is one function:

The table is controlled (one expression changed at a time in one function). The reason is a hypothesis, and the shape
was measured in this one function only.
