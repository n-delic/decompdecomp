---
title: KMC GCC -g: a parameter read through a const pointer lets the float loads move above the saves
kind: finding
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: observation
date: 2026-12-22
---

An N64 vector normalize (56 instructions, writes a unit vector to a second argument, returns it) built with
KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2 -g`. With everything else right (score 450), the only rows left were the
prologue: ours saved `$ra` and `$s0` first, the target saves `$s0` just before the compare and `$ra` in the branch's
delay slot, with the three `lwc1` of the input above both.

The change: read the input through a pointer to `const` (`((const f32 *)in)[1]`, or a `const Vec3f *s` local).
The loads are then unchanging, so the second scheduler need not keep them after the register saves. 450 -> 0 under
the `-g` profile (the app's judge). The library reaches it with `const_read_local_pointer` for a pointer local and,
since decomp-repair #4692, with `const_pointer_parameter` for a cast subscript of a parameter.

A record pointer without `const` does not help (still 450). Line layout matters under `-g` as well: the loads and the
sum of squares have to share one source line (with `const` but four lines: 300). The saved best under the project's own
flags stood at 950: the function needs `-g`.

One function, judged by the app; the scheduling rule is the one `const_read_local_pointer` describes, not reread in
the compiler source here.
