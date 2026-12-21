---
title: IDO -O3 static helper matched in one unit with its caller and the caller's other static helpers
kind: function
compiler: ido-5.3 -O3 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

A 44-instruction leaf in an N64 racing game that links SGI's audio library: a float in `$f12` beside integers in
`$a0`, `$a1` and `$a2`, which no function compiled alone can receive. It is the envelope mixer's volume estimate, a
`static` helper called twice by one library function. That caller also calls a second static helper, which calls a
third. Exact with `ido-5.3 -O3 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`.

The source change, and the measured result before and after (scores, `fast_judge.py`, then the app's own judge):

- Saved best, compiled alone at `-O3`: 110, register rows only (`$a1/$a2/$a3` for `$a0/$a1/$a2`).
- The library's published bodies, unchanged, in one source with every static helper under its project name: **0** for
  all four bodies (the three helpers and the caller), which is the most a unit may hold. The app accepted it.
- An exported leaf the third helper has inlined (`_ldexpf`) must be in the source as `static`, so that it is inlined and
  emits no body. An exported one it really calls (`_frexpf`) is a prototype.

Failed experiments that would otherwise be repeated:

- The same unit under `ido-7.1 -O3`: 730 for the helper, 1590, 0 and 740 for the others. Try both IDOs.
- The inlined leaf as a prototype: 4859 for the third helper, 20 for the second, 274 for the caller, still 0 for the entry.
- No prototype for the called one: 575 for the third helper.
- Helpers left under the library's own names: the entry scores 0, but `app/compiler_context.py` looks each body up by name
  in the project, so such a unit is not accepted. An entry at 0 is not yet a match: check every body.

What is controlled evidence and what is one function:

One unit; the two sibling helpers were judged 0 in isolation, not submitted. The rule behind it is
`finding/ido-o3-ipra-static-float-arg-a0-f12.md`; that a helper with one calling function is matched this way,
instead of set aside, is what this adds. The app's `library_units.py` renames one helper only and drops the inlined
leaf, so it can't build this unit yet (repair list).
