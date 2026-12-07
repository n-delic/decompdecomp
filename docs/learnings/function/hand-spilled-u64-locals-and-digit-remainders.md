---
title: hand-spilled u64 locals and digit remainders in place
kind: function
compiler: sn-n64-272-0001 -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-07
---

What the function (or case) looked like and the exact compiler and flags:

An N64 racing game's 167-instruction time-to-digits function: a `u64` tick count read from a record, divided by
10, 10, 10 and 6 through libgcc's `__udivdi3` (named `unsignedDiv64` in the project: an 8-instruction wrapper that
calls `__udivmoddi4` with a null remainder pointer), the remainders and the 16-bit minutes/hours digits stored as
eight bytes after a `captureTimerValue(s)` guard. The target keeps two of the 64-bit values in stack slots
(spilled pseudos: stored right after the call, reloaded for each use, the low byte read with `lbu 0x1f($sp)`), and
each 16-bit remainder in its dividend's register (`subu $s7,$s7,$v0`). Built by `sn-n64-272-0001 -O1`.

The source change, and the measured result before and after (scores, the judge used):

Saved best before: 440 under the function's old profile (gcc-2.8.1-pm-sn-as), 300 under 0004, 325 under 0001, with
explicit helper calls, `volatile` on the two spilled locals, a `__builtin_memcpy` load and `((u8 *) (&q1))[7]`
byte reads to pin them to the stack. Edits from it, judged with the app's judge worker (`fast_judge.py --toolchain
sn-n64-272-0001`), every combination of the five measured:
1. the three 16-bit remainders taken in their dividends (`a1 -= a0 * 6;`, not `d5 = a1 - (a0 * 6);`, the reused
   `q4 = a0 - (fp * 10)` included): 325 -> 230. Family `remainder_in_dividend`.
2. the two locals unpinned together: `volatile` dropped, the `memcpy` written `n = s->unk8;`, the byte reads written
   `(u8) q1`: 230 -> 0. Each part alone is worse (volatile alone 330, memcpy alone 820, both without the byte reads
   1207): a local whose address is taken is never a pseudo, so the compiler cannot spill it the way the target did.
   Family `memcpy_local_unpin` (the existing `volatile_local_drop` only drops the qualifier, one local at a time).
3. not needed: the hand-split `(r * 4 + q1) * 2` (any spelling scores the same), and writing the helper calls as
   `/` (a libcall to `__udivdi3`): explicit calls with `u64 unsignedDiv64(u64, u64);` match too.
Profile: `sn-n64-272-0001 -G0 -mips3 -O1 -mgas -meb -mhard-float`, applied through a `compiler_experiments` trial.

Under `sn-n64-272-0004` the same C is 3 rows off and needs the parameter copied into a local (`S *s = arg;`,
`entry_parameter_copy`): local-alloc doubles the live length of a pseudo with a REG_EQUIV (the parameter's stack
home), which drops the record pointer below the spilled `u64`s in global-alloc's order. Even then reload inherits
the first dividend from `$t0` where the target reloads it from its slot. 0001 needs no copy and has no such row.

Failed experiments that would otherwise be repeated:

Earlier agents spent weeks at 300 under 0004 on the pinned form: declaration orders, unsigned types, narrowed digit
types, `volatile` unions, `memcpy` byte reads, word-pair arithmetic (3870) and a four-`s32` prototype (2680). None
of them could work: the pins themselves were the difference.

What is controlled evidence and what is one function:

One function; the 2^5 grid of the edits above is controlled (same source otherwise, same judge). The REG_EQUIV
live-length doubling is read from the compiler source (local-alloc.c, `reg_live_length[regno] *= 2`).
