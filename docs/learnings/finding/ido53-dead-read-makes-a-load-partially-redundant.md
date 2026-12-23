---
title: IDO 5.3 -O2 loads two fields early and again after a call when an earlier empty `if` reads them
kind: finding
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

Two small weapon-sprite state setters in an N64 first-person shooter (`ido-5.3 -O2 -mips2`). The C everybody writes is
`if (state->misc1) { psp->sx = state->misc1 << 16; }`, one load per use. The target has both `lh` loads before the
first branch and loads the fields again in the arms: uopt's partial redundancy pass had already seen an earlier read
of both fields.

The source change, and the measured result before and after (scores, the judge used):

`m1 = state->misc1; m2 = state->misc2; if (m1 || m2) {}` before the real tests, with `m1` and `m2` as `int` locals,
and the later uses still reading the struct. Both functions went to 0 with `fast_judge`, and 0 with the app. The
sibling needed `if (m1 && m2) {}`. The empty `if` is scaffolding: it stands for a read the original made that we
cannot see (probably a macro or a compiled-out check), so say so in the function's note.

Failed experiments that would otherwise be repeated:

- Using `m1` and `m2` in the later assignments: the second loads disappear.

Two register-only near-misses from the same game, worth trying first because they cost one line each:

- The return type of an ignored call decides whether `$v0` is free around it. A clear or copy helper declared as
  returning a pointer (`void *clear(...)`) closed 35 -> 0 and 95 -> 0. The reverse closed another: two callees with no
  prototype (implicit `int`) declared `void` took a 200-instruction function from 370 to 0 (370 -> 35 for one of them,
  370 -> 335 for the other).
- `s1 = (a = p->sub) - base;` and `a = p->sub; s1 = a - base;` do not schedule the same: the separate statement
  loads the pointer before the global base (20 -> 0), the nested assignment stays at 20.

What is controlled evidence and what is one function:

The prototype scores are measured with nothing else changed. The dead read is two functions of one game.
