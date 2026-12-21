---
title: A positional sound start's bare sqrt.s is -ffast-math under SN GCC 2.7.2 too, and its give-up break is the callback tail copied
kind: function
compiler: sn-n64-272-0006 -G0 -mips3 -O2 -mgas -meb -mhard-float -ffast-math
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

A 166-instruction N64 routine that starts a positional sound effect, a sibling of the game's plain "start a sound"
routine (search_break_tail_return came from that one). It bails out while a pause flag is set, traps an id over the
table's size (`pfsErrorMsg = ...; *(s32 *)0 = -1;`), hands off to the plain routine when a global says so, then
searches 16 sound slots for a free one: for the first free slot it subtracts the listener's position from the source
(three halfwords), rotates the difference by the listener's matrix into a global `s32` vector, takes an angle of
`x + z` (a callee with an `s16` parameter), clamps it to +-0x400 and scales it to a pan (`pan * 63 / 1024 + 63`), and
turns `sqrtf` of a squared length into a volume (`25000 - d * 24000 / 8192`, 1000 past 0x2000, times the volume level).
At or under 1000 it gives up; otherwise it clamps, fills the slot (sfxStart's record and store order) and posts it.
After the loop, `if (cb != NULL) cb();`. The saved best was 4460 under 0004; the area's compiler was 0006.

The source change, and the measured result before and after (scores, the judge used):

App fast judge, `sn-n64-272-0006 -G0 -mips3 -O2 -mgas -meb -mhard-float` (plus `-ffast-math` from step 2); the app's
`compiler_experiments` trial was exact and `suggest` saved it for this function.

| step | edit | score |
|---|---|---|
| 0 | plain rewrite from the target: sfxStart's `Slot` record, typed position and vector records, `for` with its own counter, early `break` at the give-up test | 1250 (0004: 2335) |
| 1 | `-ffast-math`: the target's `sqrt.s` has no `c.eq.s` self-test and no library retry | 525 |
| 2 | `x + z` summed into an `s32` local first (passed straight to the `s16` parameter, GCC narrows both loads to `lhu`) | 95 |
| 3 | the pan scaled and offset in two statements (`pan = pan * 63 / 1024; pan += 63;`) | 85 |
| 4 | the give-up `break` written as the tail it reaches: `if (cb != NULL) { cb(); } return;` | 15 |
| 5 | the sum held in the distance local (one local for the sum and the distance; also exact with the volume local) | 0 |

Step 4 swaps the callback and the id between `$s5` and `$s6`: the copy's two extra references raise the callback's
allocation priority past the id's, and cross-jumping merges the copies after allocation (the target has one tail).
Step 5 is `scalar_storage_reuse` (prove_chain found it from step 4); step 4 is now `search_break_tail_return`
(decomp-repair#3944 widened it to a `break` in an `if` mid-loop).

Failed experiments that would otherwise be repeated: an `s16` sum local, a cast `(s16)sum` with an `s32` prototype,
a separate `s16` copy, a volatile vector, `sum = x; sum += z;` (all identical: the sum's register is local-alloc's
choice until it shares a global pseudo); a `cb` copy of the callback parameter (520); an inline-asm `sqrt.s` (the
judge refuses inline assembly). Without `-ffast-math` the call to `sqrtf` does not link (no such symbol in this game).

What is controlled evidence and what is one function: one function, matched; the `-ffast-math` reading agrees with the
sn-n64-281 overlay spawner entry and the app's `profile_hypotheses` probe (which could not run here because the stored
m2c draft did not compile).
