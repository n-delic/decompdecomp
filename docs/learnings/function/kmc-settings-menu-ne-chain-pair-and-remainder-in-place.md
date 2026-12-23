---
title: KMC settings menu, a != chain's leading pair tested apart and a remainder taken in place
kind: function
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

An N64 per-player settings menu of 435 instructions, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`: a `for` loop over
the players drawing six rows, each "pick a colour with `f(K)`, `sprintf` into a stack buffer, centre it, draw it". The
colours are two-level choices (`7`/`1` selected or not, `0x12` disabled), and the last row is disabled when a table
entry's remainder by 21 is one of ten values. The m2c draft scored 20722; a typed rewrite from the target scored 7497
at its first compile.

The source change, and the measured result before and after (scores, the judge used):

All scores from the app's judge (`fast_judge.py`, then `compile_and_diff`).
- `s32 y` for a value read from an `s16` member and only used in sums (`s16 y` loads it `lhu`; the target has `lh`):
  7497 -> 6447 with the next edit.
- One call per arm instead of a colour local: `if (x == 0) { f(7); } else { f(1); }`, not `c = 1; if (x == 0) c = 7;
  f(c);` (jump.c turns the latter into store-flag arithmetic, `sltiu; negu; andi; ori`): -> 5147.
- `char buf[24]`, not `[48]`: the frame's extra 0x18 is three dead 8-byte slots of the duplicated `for` exit test (its
  HImode load is shared with the body's `playerCount == 1`, the target's `lh` + `lhu` pair; reload gives the dead shift
  temporaries stack slots), so the buffer is that much smaller than the gap suggests: 3167 -> 3145 (22 frame rows).
  `if (n > 0) do { } while` fixes the frame with `buf[48]` but loses the shared `lhu` (4235).
- The positive test first in every two-way call: `if (flag != 0) { f(7); } else { f(0x12); }`, not `if (flag == 0) {
  f(0x12); } else { f(7); }`, in both levels and both blocks: 3145 -> 1685; the same with De Morgan in the next block,
  `else if ((bank == 0) && (v % 21 != 6)) f(1); else f(0x12);`: -> 1105.
- The `!=` chain's first two values tested apart: `if ((m == 2) || (m == 3)) f(0x12); else if ((m != 4) && (m != 6)
  && ...) f(1); else f(0x12);`. GCC 2.7.2's fold makes `m != a && m != b` of a simple local one `&`, and two adjacent
  constants a range test; left to right the range then pairs with the third value and every later pair shifts. The
  target has `addiu -2; sltiu 2; bnel` alone, then `xori 4; sltu; xori 6; sltu; and`: 1105 -> 65.
- The remainder in place, `m = tbl[i][idx[i]].v; m %= 21;`, not `m = tbl[i][idx[i]].v % 21;`, so the final `subu`
  overwrites the loaded word's register (`subu $a0, $a0, $v0`): 65 -> 0.

Failed experiments that would otherwise be repeated:

- `u8`/`s16`/`s8`/`u16` for the colour local: no change (7097 each); only the per-arm calls removed the store-flag.
- The `x + K` positions computed into a local before the call: worse (6437); the conditional stays in the argument.
- Writing the y choice as nested `if`s, `||` of `&&`, or with the arms swapped: same code and frame as the ternary.
- `(m == 2) || ... || (m == 20)` and the plain `&&` chain of `!=`: grouping `[2,3]&4, [6,7]&12` (1105 or worse).
- The remainder declared in its block, or `m` declared first or last: 65 each; only the in-place `%=` moved it.

What is controlled evidence and what is one function:

One function, verified by the app's judge (matched, 0). The fold grouping explanation is read from GCC 2.7.2's
`fold_truthop` behaviour and the target's instruction pairs; the dead exit-test slots were read from this compile's
greg/lreg dumps (pseudos with no hard register, one kept by a `(use)`). decomp-repair #4980 adds the last two steps as
rules (`ne_chain_leading_pair_split`, `postfix_dividend_remainder_in_place`); the arm swap and the buffer size are on
the repair list.
