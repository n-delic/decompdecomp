---
title: IDO 5.3 pool-slot allocator with an inline flag read: the structure is a sibling's, three rows of v0/v1 remain
kind: finding
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: observation
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

An 85-row N64 pool-slot allocator (`(s32 *slots, u8 *count, u8 max, u8 *fails, s32 tag)`) of a game whose project default is
`ido-7.1 -O2 -mips2 ...`: scan `slots[0..count)` for a non-null entry whose byte at +0xF1 is 0, else allocate in place
(`jal` a constructor on `&slots[i]`, `debugPrintf` on failure, `*count += 1`). Four more functions of the unit have the same shape
(different flag offsets and strings), and four matched siblings (`acquire*Slot`) differ only in calling an accessor for the flag.
Saved best 639 was m2c's draft with `__repair_home2`, `if (0) goto` scaffolding and `& 0xFFFFFFFFFFFFFFFF` noise.

The source change, and the measured result before and after (scores, the judge used):

- Profile: `ido-5.3` (the target has `andi $t6,$a2,0xff; move $a2,$t6`, a non-in-place mask; ido-7.1 masks in place). Typed rewrite
  from the matched sibling's C (result/found/foundIndex/i/handle locals, `for (i = 0; i < *count; i++)`, `slotPtr = (s32 *)((u32)slots + (u32)i * 4)`),
  judged with `fast_judge.py --toolchain ido-5.3 --replace-flags=...`: 1139 (7.1, m2c-shaped typed C) -> 629 (5.3) -> 200 (sibling shape) -> 195 (`found = 0` before `result = 0`).
- `prove_chain.py --families all` from 195: `load_temp_first_use_inline` 25, `allocation_initialization_order` 15 (the first test
  reads `slots[i]`, the second `handle`, which was assigned from it: `handle = slots[i]; if (slots[i] != 0 && *((u8 *)handle + 0xF1) == 0)`).
  The same run with `--max-judged 3000 --combine 40 --lookahead 3` finds nothing under 15.
- Left at 15: three register rows. The target loads each entry into `$v1` and tests/reads through it; ours loads it into `$v0`
  (the redundant `slots[i]` is an expression temp in `$v0`, the `handle` variable is `$v1` and only the post-call read uses it).
  Without the redundant read the loop's `handle` lands in `$v0` and the counter in `$v1` (195, every `$t` one off).

Failed experiments that would otherwise be repeated:

All at 15-25 or worse under 5.3: declaration order (six permutations of the five locals, ~30 tried), `register` on each local, `s32`/`u8 *`/`void *`/`u32` handle types,
`while` for `for`, `(handle = slots[i]) != 0` inside the test (200), dead locals assigned in the loop, `foundIndex = 0` (510-520), initialising
`handle`, `-Wo,-nosched` (15), `-O3`, `-mips1`.

What is controlled evidence and what is one function:

One function (and its four siblings, which share the target's shape); not matched. The profile reading (5.3 for a non-in-place `u8` mask) and the
sibling shape are measured; the v0/v1 choice for a loop load is an open permuter gap.
