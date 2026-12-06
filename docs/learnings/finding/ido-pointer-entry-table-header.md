---
title: IDO pointer entry table headers
kind: finding
compiler: ido-5.3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: observation
date: 2026-12-05
---

An N64 caller selected a pointer entry with byte arithmetic: a global base,
`(row * 10 + column) * 4`, and a four-byte header. Its saved source scored 5;
the only difference was the final addition's operand order.

Recovering a record with a four-byte header followed by pointer entries changed
that addition into the target's order. The index also needed column first:
`column + row * 10`. That combination scored 0, confirmed by the running app's
ordinary compile-and-diff judge for all 154 instructions and by a fresh matched,
score-0 summary. The compiler profile above was unchanged.

The original byte arithmetic stayed at 5 after scalar operand commutations,
pointer/integer casts, scaled pointer forms and qualifier changes. Typing the
record alone scored 40 with a plain index, or 401 with an inherited literal-zero
comma wrapper around the column pointer. The combined child removes that
wrapper and offers both orders of the index sum. A header represented by a byte
array also reproduced score 0.

An existing 400-candidate repair chain stayed at 5. This supports proposing the
type recovery and index ordering together; either isolated step can regress.
This is measured source evidence on one function. The explanation in terms of
IDO's internal address-expression selection remains a hypothesis. The compiler
trials for IRIX-emulated IDO versions errored; the current compiler with `-g`
scored 5685. No full rebuilt image was checked.
