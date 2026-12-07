---
title: vtable holder field reread
kind: function
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: observation
families: field_pointer_temp_inline, discarded_indirect_result_void, merge_disjoint_temporaries
date: 2026-12-07
---

What the function (or case) looked like and the exact compiler and flags:

An N64 C++ actor constructor (91 instructions, IDO 7.1 NCC, the flags above): a call whose result is stored to
`this+4` and passed on, three virtual calls through `this+0x27C` / `this+0x1A0` (`{s16 off; s16 pad; void (*fn)();}`
entries), a matrix set up on the stack and five float setters on a sub-object. The saved best sat at 52 for a long
time: frame right, but every vtable pointer load in `$v1` where the target has `$v0` (12 rows). A matched sibling
(93% similar, the same class) was the guide.

The source change, and the measured result before and after (scores, the judge used):

Written in the sibling's style it matched at once (fast_judge and the app's compile_and_diff, 52 -> 0). Bisected back
from the saved best (fast_judge):
- m2c's holder locals for the vtable pointer (`v = F(this, 0x27C); v->fn(this + v->off, ..)`) written as a re-read of
  the field at each use, and the call result `t = f(); F(this,4) = t; g(t)` written `F(this,4) = f(); g(F(this,4))`:
  each kind alone 7, both 0 (from the sibling-style source). New family `field_pointer_temp_inline` offers both
  together as one child.
- The fn-pointer type's return `M2C_UNK (**)()` written `void (**)()` (existing `discarded_indirect_result_void`):
  52 -> 37 alone; with the fold, the merged temporaries and float literal arguments, 30 -> 0.
- Two disjoint `this + K` pointer locals (`temp_s1`, `temp_s1_2`) as one local: frame 0x78 -> 0x70 (IDO gives every
  declared local a slot); m2c's `temp = (s8 *)p + K; temp_s1 = temp;` copy is a slot too.
- Float setters m2c declared `M2C_UNK` and called with bit patterns (`0x42B40000`) take `f32` and literals (`90.0f`).

Failed experiments that would otherwise be repeated:

Earlier attempts (notes): pointer type of the holder, declaration order, `void` on a direct callee, the pointer load
after the `$s1` store: all still `$v1`. ido-5.3 gives the same 52.

What is controlled evidence and what is one function:

One function. The bisection scores are measured with the app's own judge; the claim that IDO colours a holder local
apart from a re-read of the field is a hypothesis from the register rows, not read from IDO's source (none available).
