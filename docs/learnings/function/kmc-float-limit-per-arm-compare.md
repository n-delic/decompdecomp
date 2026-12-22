---
title: KMC 2.7.2 float threshold chosen in arms is one compare per arm; a masked call-argument local is s16
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 238-instruction N64 racing-game per-racer update (KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`, the project's own
profile, unchanged). It converts a cycle count to microseconds (`((u64) count * 64) / 3000`, OS_CYCLES_TO_USEC: a
`multu` by 0x40, `__udivdi3`, then GCC's inline unsigned 64-bit to float expansion, `__cmpdi2` and two `__floatdisf`
calls), compares it with a limit picked by the video standard and the player count, stores the flag, makes four
flag-gated calls with `frame != K` arguments (`frame = G & 3`), calls an 11-entry callback table and four slot
updates. The saved best was m2c's draft at 4929.

The source change, and the measured result before and after (scores, the judge used):

All with `fast_judge` (the app's judge), confirmed by the app (recorded 0):

- A typed rewrite of the draft: a racer record (flags at 0xFC, an array of 0x1C-byte parts with a callback at 0x18
  from 0x14C), the per-racer table as records with `u16 kind[]` (the target reads them `lhu`), the conversion as
  `usec = ((u64) D * 64) / 3000;` into an `f32`: 1080.
- `frame = gMainLoopFrames & 3;` declared `s16` (or `s8`) instead of `s32`: 460. The target computes the `andi` in
  `$a2` for the first call and copies it to `$s1` in a branch slot; a signed narrow local makes the truncation a
  copy of its own. `u8` and `u16` change nothing (1080). The library's `masked_local_narrow` finds the local but
  offers only `u8`: repair request 1797962971-abb4 asks for the signed widths.
- The limit as a variable (`if (tv == 0) limit = 36000.0f; else { limit = 30000.0f; if (n >= 2) limit = 45000.0f; }
  D = usec < limit;`) left the converted value in `$f0` and the limit in `$f2`; the target has them the other way
  round, with `mov.s $f2, $f0` after each `__floatdisf`. Written as one compare per arm,
  `if (tv == 0) { D = usec < 36000.0f; } else if (n >= 2) { D = usec < 45000.0f; } else { D = usec < 30000.0f; }`: 0.
  Each arm's constant is a block-local pseudo that local-alloc puts in `$f0` before global allocation, so the
  converted value (global, preferring `$f0` by copy) gets `$f2`; the three identical compare-and-store tails are then
  merged into one (hypothesis: jump2's cross-jumping; not checked in the dump). The library finds this step by
  itself from the 460 source (`join_tail_arm_split`, then `float_override_store_arms`).

Why the variable spelling can't work (global.c, read in the 2.7.2 source): `prune_preferences` puts `$f0` in the
limit's `regs_someone_prefers` because the lower-priority converted value has a copy preference for it, and
`find_reg`'s pass 0 skips such registers; only a limit that also prefers `$f0`, or a converted value without the
preference, would give the target. No spelling of the variable form changes either.

Failed experiments that would otherwise be repeated:

- With the limit a variable: `limit > usec` for `usec < limit`, either declaration order, a `u64` local before the
  conversion, an explicit `(f32)` cast: all 460, identical instructions. A nested ternary for the limit: 1205.
  `if (n < 2) limit = 30000.0f; else limit = 45000.0f;`: 700.
- `frame` as `s32`, `u32`, `u16`, `u8`: 1080.

What is controlled evidence and what is one function:

One function. The register reasoning is read from global.c and the dumps (`passes.py`, `explain_regs.py`), and the
per-arm compare is exact in the app. From the draft, the library folds the expanded conversion since decomp-repair
#4554 (a site of rule `u64_to_double_fold`, 4929 -> 3770); the `__udivdi3` halves fold
(`f(x / 67108864, x * 0x40, 0, K)`, 3770 -> 2923 by hand) is request 1797888054-7a18.
