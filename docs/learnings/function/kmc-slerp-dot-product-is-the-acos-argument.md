---
title: A dot product summed into $f12 is the next call's dropped float argument (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-21
families: missing_call_argument_local, call_site_prototype
---

What the function (or case) looked like and the exact compiler and flags:

An N64 racing game's quaternion slerp (105 instructions, `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2`). The saved best
(20) summed the 4-term dot product into a local, flipped its sign and the second quaternion when it was negative, then
called the arc-cosine helper as `theta = acosF();` under `f32 acosF();`. Only four register rows differed: the target
sums straight into `$f12` (`add.s $f12, $f2, $f0`), tests it (`c.lt.s $f12`), negates it there (`neg.s $f12, $f12`) and
reads it for `1.0f - dot` (`sub.s $f2, $f22, $f12`); ours used `$f2`. Nothing writes `$f12` again before `jal acosF`.

The source change, and the measured result before and after (scores, the judge used):

The value in `$f12` at the `jal` is the call's argument, which the draft dropped: global.c gives the dot local `$f12`
because of the argument copy's preference, and with no argument there is no copy. `theta = acosF(dot);` with the
prototype `f32 acosF(f32);`: 20 -> 0 (the app's judge, byte-identical). The argument alone scores 200: under the empty
declaration the float is promoted to double (`cvt.d.s`, a `$f12`/`$f13` pair), so the two edits only pay off together.

Failed experiments that would otherwise be repeated:

Earlier agents tried, all on the register rows: the declaration order of `dot`/`theta` (20), the sum split into sequential
statements (65), a block-scoped temporary for the sum (20). Register rows that all name `$f12` (or `$f14`) before a call
with fewer float arguments than the callee's matched C takes are a dropped argument, not an allocation order to tune.

What is controlled evidence and what is one function:

One function, with a controlled pair (argument alone, argument plus prototype). No library family made the combined
child: `missing_call_argument_local` reads only `$a0..$a3`, and `call_site_prototype` writes the prototype only once the call
passes an `f32`. Repair request 1797895827-a318 asks for the float registers in `missing_call_argument_local`, with the prototype
in the same child.
