---
title: IDO -O2 keeps a function-scope static in a register over a call to a function defined earlier in the file
kind: finding
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: controlled
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

An N64 display-list builder whose function-scope `static s32` counter counts every loop, with a call `gfx = f(gfx);`
between two of them. Compiled alone, `sw $t, %lo(counter)` is stored before the `jal` and `lw` reloads it after; the
target has neither. `ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul`.

The rule: for a callee it only knows by prototype, uopt assumes the call may read or write the static. For a function
already compiled in the same source it knows what the body touches, and a static the body never names stays in its
register over the call.

The source change, and the measured result before and after (scores, the judge used; fast_judge.py):

- The callee's own matched C in front of the function, in the same source: 1975 -> **0** on otherwise exact C.
- During the work, with other differences left: 5624 -> 3649.

Failed experiments that would otherwise be repeated:

- Another matched function of the file in front, without the callee: still 1975. Only the callee's body counts.
- A separate local counter for some of the loops: 7460 and 8570, where the static in every loop scored 6508 then.

What is controlled evidence and what is one function:

Adding and removing the callee's body is controlled on one function; that uopt reads the earlier procedure's summary is
the explanation, not traced. When a target keeps a static or global in a register over a `jal` and the callee is a
matched function just before it, try the unit before changing C. The app accepts such a source through `suggest`
(`app/compiler_context.py`); `app/predecessor_units.py` does not offer it yet (on the repair list).
