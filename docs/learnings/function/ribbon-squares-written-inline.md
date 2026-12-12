---
title: A ribbon renderer matched once its squares were written inline as a square macro leaves them
kind: function
compiler: sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-12
---

A 1043-instruction N64 function draws up to eight trails as textured quads. For each active trail it squares a
camera distance and a radius, culls against the camera, transforms points, and then emits the texture setup and
four vertices twice per segment. The saved m2c-derived best scored 1993. The function's own profile was already the
compiler and flags above, and the profile was not changed.

The source changes and the scores measured with the isolated fast judge, in order:

- A clean typed rewrite starting from matched sibling renderers in the same game scored 15618.
- Holding the vertex colour words in constant locals (`rg = 0x2C80; ba = 0x80FF;` at entry, `ba` as `u16`) scored
  13318. Reload rematerialises each one with `li $t2` at its uses, which is the `constant_channel_locals` shape.
- Computing the limit as `r = K * 5 / 16; lim = r * r` scored 3135.
- An unused `s32 pad[4]` local reproduced the frame's 16-byte gap and scored 3093. A matched sibling has the same
  kind of unused local.
- Writing the radius square as `r = R; r = r / 16;` and swapping the cull comparison to
  `v[2] * 120 / 160 > abs(v[1]) - rad` scored 2030.
- Making the texture u/v locals `s16` scored 1815, and making `tile` `s16` scored 1025. The app recorded 1025.
- Declaring the duplicated texture block's locals once at function scope scored 1390. This put the saved registers
  s0..s7/fp in the target's order. It made the two blocks share global pseudos, so local-alloc no longer stole s0
  and s1. Making `page` `s16` then scored 240, and the app recorded 240.
- Writing the radius square as `(r / 16) * (r / 16)` scored 230, and writing the limit as
  `(K * 5 / 16) * (K * 5 / 16)` scored 220.
- Removing the camera-difference locals `dx = e->x - cam->x` and `dz` scored 0. Each was written as its expression
  at every read, in the squared distance and in the transform row. This is what a `SQ()` macro over expressions
  leaves. The app recorded the match as byte-identical (1043 instructions).

The last step changes which pseudo holds a signed division's quotient. With a user variable, the quotient of
`dx / 512` is a fresh block-local pseudo, and local-alloc puts it in `$v0` ahead of the loads after the branch.
Written as the expression, the difference is a cse temporary and the target's registers follow. This reading comes
from the allocation dumps and was not traced line by line in local-alloc.c. Inlining the locals one at a time left the score between 50 and 290, and only
the combination matched. Run on the 240 source, the new family's first child scored 0 in one step. `prove_chain`
with every existing family stopped at 20 from that same source.

The decomp-repair family `pure_value_chain_inline` now proposes this rewrite. It covers a signed 32-bit local that
holds only a side-effect-free value, plus in-place steps such as `r = r / 16`, written as the expression at every
read. It offers the all-at-once child first.

Failed experiments: block-scoped texture locals (local pseudos) kept s0/s1 wrong until they moved to function scope.
`ba` as `s16` produced `-0x7f01` instead of `ori 0x80FF`. Parenthesising `(K * 5) / 16` and inlining the radius
load into the square both made no difference at 0.

The match is one function. The inline-square effect on the quotient's register is a hypothesis drawn from it, and
the family's judged children are how it gets tested on other functions.
