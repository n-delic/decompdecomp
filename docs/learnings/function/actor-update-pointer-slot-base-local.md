---
title: an actor update's table slot through a global pointer, a staged float argument and store order
kind: function
compiler: SN64 GCC 2.8.1 -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: verified
date: 2026-12-09
---

What the function looked like: a 626-instruction N64 actor update in an overlay without KSEG0 addresses (its float
pool is read as `lui $at, 0x21; lwc1`, so every constant is written `*(f32 *)0x2143F0`:
raw-pool-literals-unrelocated-overlay). A random-timer block, a camera-angle wrap, then a `switch` on the actor's
state byte whose case 0 moves the camera towards a node of a table reached through a global pointer
(`extern Node *gNodes;`, 0x34-byte elements) and whose case 0x14 resets the actor's position from a global.

The source changes and measurements (app judge, fast_judge.py, the saved m2c best at 25975):
- typed rewrite of m2c's draft (structs for the actor, camera and node; `gActor->` read again at each use as the
  target reloads it after each join): 3020;
- `cam->f18 > K` instead of `K < cam->f18` in a clamp: 2260; `mAC > -mA0` for the other side: 2230;
- case 0x14 written through the global (`gActor->x`) instead of a pointer local: 1550;
- `fabs` of a member in its own local, not a local shared with a later constant: 1160 (the shared one put the
  constant in `$f20`);
- the node-to-camera differences in `dx`, `dy`, `dz` locals: 855;
- a call's float argument read into a local above the store before it
  (`yaw = cam->f1C; act->vD0 = K; d = fabs(act->mAC); if (d < f(yaw, act->m2C))`): 350;
- in case 0x14, the float store `z78 = pos.z` moved above two halfword stores (`m94 = 2; mA0 = 6;`), in both arms that
  have it: 170;
- `n = &gNodes[act->node]` written `t = gNodes; n = (Node *)(act->node * sizeof(Node) + (s32)t);`: 0.

Why the last one: `&gNodes[i]` adds the scaled index to the loaded pointer as `addu $v1, $v1(base), $v0(scaled)`; the
target adds `addu $v0, $v0(scaled), $v1(base)`. The integer spelling with the global itself gives that operand order
but schedules the `lui %hi(gNodes)` up among the index arithmetic (355); the pointer copied into a local first keeps the
load where the target has it. decomp-repair's `pointer_slot_base_local` family offers both spellings.

Failed experiments that would otherwise be repeated: float literals in source (9255 locally: the app could not yet
place `.rdata` in this overlay, #6041); the `vD0` store after the three save copies (855) or between them (870/720);
`(Node *)(idx * 0x34 + (u8 *)gNodes)`, `idx + gNodes` and `(s32)gNodes + idx * sizeof` (all 170).

What is controlled evidence and what is one function: one function. The library had nothing that went from 170 to 0
(prove_chain.py, all 1275 children judged). The `lui $s0, 0x8008` row the judge shows in a call's delay slot is its
rendering of an unrelocated half; the bytes match. The room host did not know this boundary-split function's name, so
the match is recorded locally only.
