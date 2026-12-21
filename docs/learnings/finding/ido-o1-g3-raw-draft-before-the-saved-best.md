---
title: An IDO game built -g3 -O1 -mips1: judge the raw draft there first; the saved best was fitted to another profile
kind: finding
compiler: ido-7.1 -g3 -O1 -mips1, ido-5.3 -g3 -O1 -mips1
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

- About 140 open functions of an N64 racing game with saved bests up to 1000, judged under
  `-g3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul` with `ido-7.1`, and with `ido-5.3` for those left.

The rule:

- Judge the untouched m2c draft beside the saved C, at both IDO versions, whatever level the saved C suggests. Many drafts
  were exact as they stood; the saved C had scaffolding that only paid under the wrong profile.
- A frameless leaf can be `-O1` too. A leaf keeps its parameter in `$a0`, so there is no stack reload to show the level. The
  tell was runs of `addiu $a0,$a0,1` left in place: a byte reader written `*arg0++`, 800 at `-O2` and 60 at `-O1`.
- In that reader the order of the last two increments came from the last read: `G = *arg0++; return arg0;` is 60,
  `G = *arg0; arg0++; return arg0;` is 0.
- m2c writes `*p += 1; if (*p >= K) f();` for a counter whose OLD value the target tests (two loads of `*p`, the compare on the
  first). That draft is a wrong program. `if ((*p)++ < K) return; f();` was exact at 5.3 and 120 at 7.1.
- Unaligned word copies through `$at` for one word and a `$t` register for the next are one copy of an 8-byte, byte-aligned
  struct: exact at 5.3, 160 at 7.1.
- `M2C_BITWISE(f64, D)` with `D` declared `f32` is a read of an `f64` global (`lwc1` of both halves): declare it `f64`.

Measured result (score before -> after, and which judge):

- App judge, saved best -> recorded: the reader 865 -> 0, the two counters 990 -> 0 each, the struct copy 944 -> 0, the `f64`
  global 510 -> 0. All are per-function profiles.

What did not work:

- `(*p)++ >= K` around the call, without the guard return: 300 at 5.3, 420 at 7.1.
- The reader with a register parameter or separate `+= 1` statements everywhere: no change at 60. Copying the parameter to a
  local: 3475.
