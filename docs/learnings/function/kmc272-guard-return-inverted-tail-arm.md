---
title: A call test whose default fills its slot from above is a guard return, the inner leaving arm first
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

A 46-instruction N64 recursive walker over a table of 16-byte track slots: it records the slot with a helper, returns 0
when the helper says the slot was already visited, clears an accumulator at depth 0, and either stores the result and
returns 1 (a negative slot) or adds the offset and recurses on the slot's link. The m2c draft scored 200 with one
differing row: the target tests the helper's byte result with `beqz $v0, L; move $v0, $zero` (the default return value
in the slot, executed both ways), the draft with `beql $v0, $zero, L` (the slot taken from the branch target).

The draft wrapped the work: `v = 0; if (help(a, d) & 0xFF) { ..; if (a >= 0) { ..; return f(..) & 0xFF; } *out = x; v = 1;
return v; } return v;`. The source was a guard return with the inner test the other way round:
`v = 0; if (!(help(a, d) & 0xFF)) { return v; } ..; if (a < 0) { *out = x; return 1; } ..; return f(..) & 0xFF;`
(`if (..) goto L; return v; L:` as in the matched sibling walker is the same). 200 -> 0 in the app's isolated judge,
confirmed matched by the app.

Failed experiments, same flags: the guard return (or the sibling's goto form) alone: 380, the inner test's polarity
flips (`bgez` for the target's `bltz`, the leaving arm laid out first); the inner inversion alone, the call test still
wrapped: 580. Neither half is a child of the pinned library (v0.6.716) or of decomp-repair main before #4114 (prove_chain
with `--combine 8`: 338 children and 31 merges, none below 200; main's `propose`: 72 children, none below 200).

Controlled: the three spellings of the tail (`if (a < 0) { ..; return 1; }`, the same with `v = 1; return v;`, and an
`if`/`else` assigning `v` with one `return v;`) all judged 0, and `!(a >= 0)` judged the same as `a < 0`. That reorg
fills the slot from above because the default's return now follows the guard is a hypothesis from the rows (reorg.c was
not traced). One function. decomp-repair rule `guard_return_inverted_tail_arm` (#4114) writes both edits as one child.
