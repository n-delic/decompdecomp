---
title: A car reset from its m2c draft: pointer globals as records, a float copy read back, a staged path index (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

A 371-instruction N64 racing-game function that puts a car back on the track: a timer fix-up, then either a latched
track point (point triple, segment search loop, path speed, a four-wheel loop) or the start/checkpoint point, then a
model offset copied into a `Vec3f` local (`0x10($sp)`, frame 0x38) and two calls. KMC GCC 2.7.2
`-G0 -mips3 -mgp32 -mfp32 -O2`. The saved best was m2c's draft at 13540 (it read the first `s16` coordinate as an
`f32` and passed stray arguments).

The source change, and the measured result before and after (scores, the judge used):

Scores from `fast_judge.py` (the app's judge); the final source was judged exact by the app.

1. Typed rewrite from the target, reusing the matched neighbours' records (`Vec3s *gRawTrackPoints`,
   `TrackSlot *gTrackSlots` with `points` at 0xC, `s16 gTrackStartTable[][0x28]`, a racer record, a `u8` second
   parameter, `getNextTrackSegment(s16)`): 13540 -> 2680.
2. The two pointer globals as one-member records (`extern struct { Vec3s *points; } gRawTrackPoints;`): 2680 -> 940.
   The target reloads them after every float store through the racer while it keeps `gLatchedSlotId` in `$a1`: a load
   that is a member is not exempt from cse's invalidation by an in-struct store. The library's
   `global_pointer_read_record` reaches it by itself (1880 -> 425 -> 0 from the final source with plain externs).
3. Wheel loop: `racer->wheelVel[i].x = racer->speed; speed = racer->wheelVel[i].x;` instead of
   `speed = racer->speed; racer->wheelVel[i].x = speed;` gives the target's `lwc1 $f0; mov.s $f2, $f0; swc1 $f2`
   (105 -> 0 as the last edit; decomp-repair rule `float_copy_store_member_readback`, #4809).
4. Path speed index: `path = rec->path; pt = &gTrackPaths[path]; rowOff = racer->unk84E * 0x50; tbl = gPathIndexTable;`
   then `pt->points[*(s16 *) ((u8 *) (tbl + path) + rowOff)].speed * 1.4666667f` (685 inline -> 0). All insns of
   that block are single-set ("birthing") pseudos, so sched1 breaks every tie by luid and the RTL order is the output
   order: `&gTrackPaths[path]` must be its own statement before the row product (repair request 1797993607-f57d,
   extending 1797901830-2c72).

Failed experiments that would otherwise be repeated:

- `col = gPathIndexTable + path` or `&gPathIndexTable[path]` inline: 835-940; `tbl` statement with the rest inline: 500.
- The four staging statements in other orders (grid of 24): 110 (rowOff before pt), 230 (pt last), 475-593 (tbl early).
- `do { path = rec->path; } while (0);` (prove_chain's `local_weight_ladder`): 210, scaffolding, not kept.
- `racer->wheelVel[i].x = speed = racer->speed;`: same as the plain copy (no `mov.s`).

What is controlled evidence and what is one function:

The one-member-record reloads and the sched1 luid tie-break are read from this function's dumps and grids (one
function). Each edit's score alone was measured against the exact source (records off 1880, read-back off 105, staging
inline 685, without `pt` 230): controlled for this function.
