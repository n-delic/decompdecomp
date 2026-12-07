---
title: Actor steering, 5880 -> 0, signed casts on unprototyped-call arguments and a missing stack store
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-06
---

What the function (or case) looked like and the exact compiler and flags:

A 476-instruction N64 actor-steering routine (KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2 -g`): picks the other
actor of a linked pair, fills a stack `f32 d[3]` with the offset to a waypoint or to that actor, calls an aiming
helper that returns the angle in `$f0`, wraps the angle into (-pi, pi], then chooses a turn and speed and calls an
unprototyped `setActorAnimation()` seven times with halfword fields of a record of `s32` animation ids.

The source change, and the measured result before and after (scores, the judge used, `fast_judge.py`, then the app):

Rewriting m2c's draft as plain C from the target reached 0 in five edits (5880 -> 2170 -> 1870 -> 1092 -> 660 -> 0):
the callee name the assembly shows; the aiming helper declared `f32` and its result used (m2c read an unset `$f0`);
`*arg1` read after the call that precedes it, not cached before it; the waypoint tables declared
`extern f32 gWaypoints[][3]` (m2c read the first through `char`, which also left a spilled address and an 8-byte larger
frame); `d[1] = 0.0f` written after `d[0]` in the second arm (written first, reorg put it in both `beql` slots).

Asked whether the library reaches it from the saved best (`prove_chain.py --families all`): 5880 -> 1890 in eight steps,
then it stalls. By hand from there:
- the `(s16)` casts m2c wrote on `setActorAnimation(arg0, (s16) M2C_FIELD(arg4, u16 *, 0x26), 0)` (the callee has no
  prototype, so the cast makes the caller sign-extend, `lh` / `sll; sra`, where the target has `lhu` / `andi 0xFFFF`):
  all seven dropped, 1890 -> 590; with the `f32` helper return, 280. No family touched argument casts:
  decomp-repair `unprototyped_arg_sign_cast` (decomp-repair#2710) drops them all in one child.
- m2c left out the first arm's `d[1] = turn;` store (the target stores `$fs2`, known to be 0.0, at `0x14($sp)`; the
  other arm stores `$zero`): 280 -> 180, and dropping a `__repair_pin_0` fence 130. Still a gap: no family adds a
  stack-array element store that one arm lacks and its sibling arm has.
From the intermediate states the library does close the rest: `store_run_move` (660 -> 0), `assignment_at_use`
(the `*arg1` cache, 801 -> 0), `shift_add_base_first` + `commute_factor` (the char table read, 1082 -> 0).

Failed experiments that would otherwise be repeated:

`prove_chain` from the 130 state reached 120 (`run_weight_scope`) and stalled at its 2000-variant cap; the clean
rewrite's `while` loops (not m2c's `if (..) do { } while`) are what the exact source has there.

What is controlled evidence and what is one function:

One function. The cast rule (an unprototyped callee's argument is promoted at the call, so a signed narrowing cast
decides `lh` versus `lhu`) is C's default argument promotion and holds for any callee declared `T f();`.
