---
title: fallthrough guard block as early return
kind: finding
compiler: sn-n64-281 -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: observation
date: 2026-12-06
---

What the function (or case) looked like and the exact compiler and flags:

A 100-instruction N64 Controller Pak save routine (SN GCC 2.8.1, the flags above). After an init call and three
early-return error checks, m2c wrote the rest as `if ((v != 3) || (checkPakSpaceForSave(1) != 0)) { if (rec->used)
{ A = 1; ... } else { B = 1; ... } } goto block_13; ... block_13: return 0;`. The body stores the literal 1 in both
arms. With the body inside the guard's arm, the 1 is kept in a saved register (`$s2`) across the guard's call (an
extra frame slot, `sw $ra, 0x1c`); the target loads it afresh in each arm after the call (`addiu $v0, $zero, 1`).

The source change, and the measured result before and after (scores, the judge used):

`if ((v == 3) && (checkPakSpaceForSave(1) == 0)) { return 0; }` followed by the body at the outer level (the trailing
`goto block_13;` kept). fast_judge (the app's judge-worker): 521 -> 420 alone. From there the existing families reach
0: `statement_slide` (420 -> 40) and `allocation_lever` (40 -> 0, a store moved below the index store). The same
order fix by hand from a typed-record rewrite was `D_800728C8 = 1; sMessageLogIndex = idx; D_800728D0 = 0;` (80 -> 0,
found by a 96-candidate `grid.py`). decomp-repair `fallthrough_exit_guard_return` (0.6.766+) emits the edit, both as
the term-by-term negation and as `!(...)`; both judged 420. `shared_exit_guard_return` already covered a body that
ends in its own `goto L;` and did not fire here.

Failed experiments that would otherwise be repeated:

- From the 521 state: writing `D_80072954 = 1;` for m2c's `D_80072954 = temp_v0;` (temp known to be 1): 521, no change.
- Swapping the `D_800728DC = 1; D_800728E0 = 0;` order back: 531.
- Rewriting the byte-offset record access as a typed `Rec44 sMessageLog[]` array on top of the 521 state: 1126.
- `prove_chain --families all --max-judged 0` from the m2c draft: 2251 -> 521 in seven steps, then 666 children of
  step 8 all no better.

The start of the function: the import had three stray words (`lw $v0, 0x34($s0); ori; addiu`, reading registers
nobody set) before the 16-byte-aligned real entry. The pending `trim_start` proposal was approved; the function then
had its own extent.

What is controlled evidence and what is one function:

One function. The register mechanism (a literal stored on both sides of a call kept in a saved register when the
body is the guard's arm) is a hypothesis from the rows, not read in the compiler's source.
