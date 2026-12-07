---
title: a float constant chosen by nested ifs, passed to one call, written as a call per leaf (-O2 -g)
kind: function
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: controlled
date: 2026-12-06
---

What the function looked like: a 212-instruction N64 actor task loop. It waits on a flag, then every frame checks two
linked objects for a polygon-edge hit, pushes both apart along normalised XZ offsets scaled by `sqrtf` of their
speeds, plays a sound, wraps an angle into (-pi, pi] and spawns an effect with a heading of -270, -90, 270 or 90
degrees picked by two nested tests. The saved best (6724 under plain `-O2`) was tuned to the wrong profile: its 12
nearest matched neighbours use `-O2 -g`.

The source change and measurements (fast_judge under `-O2 -g`, then the app's compiler trial and `suggest`):
- plain C rewritten from the target, with `extern f32 sqrtf(f32);` declared (the builtin then emits `sqrt.s`,
  `c.eq.s` and the errno fallback call the target has; left implicit it is a `double` call): 3735;
- the flag wait loop with `pos = self + 0x68;` after it (reorg fills both branch slots with it), one variable reused
  for the sum and its root (`t = x*x + z*z; t = sqrtf(t) * 4.0f;`: the sum takes the callee-saved register the scaled
  result keeps across the next call), and a separate local for the heading: 3090;
- **the heading call made in every leaf** instead of `r = -90.0f; if (ang > -0.349f) r = -270.0f; ... spawn(self, r,
  1);`: 1900. With one call, `r` is an SFmode pseudo in an FPR and reaches `$a1` with `mfc1`; with a call per leaf each
  literal goes straight into `$a1` with `lui`, and cross-jumping merges the four `jal`s into the target's one;
- the speed loads written inside the sum (`t = *(f32 *)(o + 0xA0) * *(f32 *)(o + 0xA0) + ...`) instead of `a = ...;
  b = ...; t = a * a + b * b;`: 0. Under `-g` each statement's line note is a label to gas, which pads the load delay
  before `mul.s` with a `nop` it does not emit inside one statement (decomp-repair `reload_temp_inline` finds it).

Permuter gap closed: `nested_assign_call_arms` already distributes a call over a tree of `if`s that set one argument,
but only for integer literals, braced arms and a variable declared alone on its line, so it never fired here. The new
decomp-repair family `float_select_call_arms` braces single-assignment arms, takes float literals and multi-name
declarations and reuses that walk. From the 3090 source its child judges 1900, and that child with the loads inlined
judges 0.

Failed experiments: the saved best's own `if (s != s) s = sqrtFloat(...)` guard (a second compare and call); the
heading kept in a float local (3090: `mfc1` plus four `mtc1`).

What is controlled evidence and what is one function: the call-per-leaf step is controlled (undone in the exact source,
the family recovers it, judged 3090 -> 1900 -> 0); the `-g` line-note `nop` and the sum/root variable reuse are one
function.
