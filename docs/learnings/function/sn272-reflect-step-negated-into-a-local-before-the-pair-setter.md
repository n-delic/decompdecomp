---
title: the inline pair setter's last register comes from the negated step taken into a local before the reflection
kind: function
compiler: sn-n64-272-0006 -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 59-instruction N64 object stepper, SN GCC 2.7.2 build 0006 `-G0 -mips3 -mgp32 -mfp32 -O2`, the shape
`sn272-inline-pair-setter` describes: a 16.16 x step, a dead `lhu 0x2A` (y stepped by zero), x and y copied to a
frame pair, x reflected off two limits with the velocity negated (`nor; addiu 1`), the pair stored back. Writing the
setter inline left 440; a hand version with plain stores reached 260, its dead load scheduled late.

The source change, and the measured result before and after (scores, the judge used):

```c
static inline void set(XY *v, s16 x, s16 y) { v->x = x; v->y = y; }
o->sub.w += o->vel;
set(&o->pos, o->pos.x + (o->sub.w >> 16), o->pos.y + 0);
o->sub.w = o->sub.h.lo;
set(&p, o->pos.x, o->pos.y);
if (p.x < LO) {
    v = ~o->vel + 1;          /* s32 v, taken before the position is reflected */
    p.x = 2 * LO - p.x;
    o->vel = v;
}
```

`fast_judge.py` under the profile above: inline setter alone 440, plus the negated step in an `s32` local before the
reflected x 0 (accepted by the app, per-function profile). The hand stores (no inline) stay at 260 with or without
the local; the inline with the field `o->vel = ~o->vel + 1` written in place stays at 440.

Failed experiments that would otherwise be repeated: the setter given the 16.16 high half (`o->sub.h.hi`) instead of
`o->sub.w >> 16` (1560, 1120 with the local); a negated-velocity local without the inline setter (260).
