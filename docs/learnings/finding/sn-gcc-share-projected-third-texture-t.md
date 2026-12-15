---
title: Share the narrow third texture coordinate across projected face arms
kind: finding
compiler: sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-14
---

In an N64 renderer, several switch arms each decoded their own third texture T value
from byte five of a scratch buffer. The decode multiplies an unsigned byte by 16.
The result fits in a signed halfword before the renderer writes it to the vertex.

Reusing the existing narrow coordinate in the projected triangle arms and some quad
arms let the compiler share its storage with the native face paths. One projected
quad arm kept a signed word local for both its base draw and its overlay. On the
same candidate, a halfword local for that arm scored 59314. The word local scored
59184 and reduced the saved score from 59264. The stack frame went from 0x1e0 to
0x1c0. These scores came from linking with the original compiler profile. The
function remained open.

The rewrite is `reuse_projected_third_texture_t`. It checks that every use
comes from the bounded decode, reaches a halfword T store and stays within its
switch arm. It also offers keeping a word local in a two-draw arm.
