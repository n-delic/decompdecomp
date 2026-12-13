---
title: Call-argument offset sums staged in locals the function reuses later (660 -> 0)
kind: function
compiler: sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-13
---

What the function (or case) looked like and the exact compiler and flags:

A 1001-instruction N64 game-state update (ROM mode, SN64 GCC 2.7.2, `-G0 -mips3 -O2 -mgas -meb -mhard-float`). Twice it
spawns an effect at a camera position plus a random offset:
`spawn(cam.x + ((*rnd++ - 0x80) << 9) + SIN(cam.angle) * 4, cam.y - 0x18000, cam.z + ((*rnd++ - 0x80) << 9) + COS(cam.angle) * 4, ...)`.
Much later, unrelated, it computes a squared distance from two locals `dx` and `dz` (`dx = (t.x - o.x) >> 8; ...`).
The target sums each offset in a temporary register first (`addu $a2, $a2, $t1`), loads `cam.x` straight into `$a0`,
and keeps the distance test's `dx`/`dz` in `$t1`/`$t0`, with `$a0` free for a `beqz` delay-slot fill just before it.

The source change, and the measured result before and after (scores, the judge used):

Writing each offset into the later locals first matched it:
`dx = ((*rnd++ - 0x80) << 9) + SIN(cam.angle) * 4; dz = ...; spawn(cam.x + dx, cam.y - 0x18000, cam.z + dz, ...);`
in both calls: 660 -> 0 (the app's judge, linked bytes identical). It fixed three regions at once: the two calls' add order
and registers (~230 each) and the distance test's registers plus the missing delay-slot fill (~120). A hypothesis read
from the greg dump, not the compiler source: as a single-set temporary the offset was local-alloc's and was summed in place;
reusing `dx`/`dz` makes each a pseudo with two sets, so global.c allocates it, and its conflicts across both lifetimes
push the distance test off `$a3`/`$a0`. The family `argument_sum_dead_local` (decomp-repair) offers this rewrite.

Earlier steps on the same function (each scored by `fast_judge`): state fields as separate globals rather than one struct
(cse shared one `la` base for a struct's fields: 14241 -> 3900), typed player/target/camera structs (-> 1010), and a
`do { } while (0)` around two constant stores so sched1 kept three loads after them (1010 -> 790; it stays in the matched
source as scaffolding).

Failed experiments that would otherwise be repeated:

- Grouping the offset, `cam.x + (a + b)`, or a `do { } while (0)` fence around each call: 660 at best (790 before), with
  the add order and the later distance test's registers still wrong.
- A fresh local per offset (`ox`, `oz`) before the call, inside or outside a fence: 810-3800.
- The offset as an inline helper (`randOffset()`): 3111.
- Every association of the three terms (seven spellings, grid): none under 660.
- Reusing `dx`/`dz` for the earlier `atan2` call's arguments instead: 680.

What is controlled evidence and what is one function:

One function. The repair family's unit test checks only that the rewrite is offered; the score change is this function's.
