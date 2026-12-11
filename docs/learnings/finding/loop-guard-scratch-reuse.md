---
title: Exchange index and sentinel scratch lifetimes between loop entry and the backedge
kind: finding
compiler: sn-n64-272-0001 -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-11
---

What the function (or case) looked like and the exact compiler and flags:

In a 259-instruction N64 display-list routine, the initial row is an unsigned halfword and its sentinel is
signed. A signed word holding the row index in its high half carries the value through a guarded loop.
The expected entry computed that word in `$v0`, copied it to `$a0`, then shifted `$v0` back for the sentinel
test. The expected backedge instead shifted the carrier into `$v1` and compared it with the sentinel in `$v0`.

The source change, and the measured result before and after (scores, the judge used):

- Initial machine draft: 2586. Repairing the byte strides, the halfword link and the byte-offset call
  argument, then adapting the sibling loop's signed carrier and guard, brought the app's saved score to 110.
- Using the entry temporary for the actual signed index at the loop head and backedge kept the copy,
  but allocated the temporary to `$v1` and left 13 register mismatches. Reusing a second, mutable sentinel
  local in both tests reduced that to five register rows, for scores 65 and 25 respectively.
- Give the shorter-lived local the shifted index at entry, copy it to the loop carrier, and narrow the
  same local for the entry test. The longer-lived local holds the sentinel for the entry test, then
  takes the signed index at the head and backedge. Use the shorter-lived local for the sentinel at
  the backedge. There are no added operations. Score 0 in the isolated linked judge and the running app.

Failed experiments that would otherwise be repeated:

At score 110, CSE made the loop carrier canonical and the combiner discarded the now-unused copy.
At score 65, GCC's global allocation dump showed a hard `$v0` conflict for the longer-lived pseudo.
Using the same pseudo for output words, texture indices or the physical address call result did not fix
that conflict. A separate constant sentinel was coalesced. Neutral arithmetic to make the entry scratch
live at the end of the loop interfered with loop hoisting and regressed.

What is controlled evidence and what is one function:

The exact judge and RTL observations are from one function on the stated compiler and flags.
`loop_guard_scratch_reuse` in decomp-repair offers the reciprocal reuse as a combined child for the
guarded signed-carrier loop shape. The library test uses a synthetic loop.
