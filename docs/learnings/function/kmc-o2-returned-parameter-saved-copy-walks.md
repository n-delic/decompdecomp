---
title: A returned pointer parameter walks as the cursor, its saved copy is returned and reused as an arm's walker (KMC GCC 2.7.2 -O2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 103-instruction text append in an N64 racing game (narrow strings, and wide ones marked by a leading 0xFF byte):
`u8 *f(u8 *dst, const u8 *src)` finds the end of `dst` (narrow, or wide pairs), converts a narrow `dst` to wide through
a 256-byte stack buffer when `src` is wide, appends `src` and returns `dst`. The function's own profile,
gcc-2.7.2-kmc `-G0 -mips3 -mgp32 -mfp32 -O2`. The saved best was m2c's draft at 7201. The target opens
`move $a2, $a0; move $a3, $a2; lbu $v1, 0($a3)`, keeps the byte `c = *dst` in `$a0`, the cursor in `$a2` and the
returned pointer in `$a3`; in the convert arm `$a3` walks the old string (`addiu $a3, $a3, 1` and a copy loop) and is
then set back with `move $a3, $a2` before `sb 0xFF, 0($a3)`.

The source change, and the measured result before and after (scores, the judge used):

All scores are the app's judge (`fast_judge.py`, then `compile_and_diff`).
1. Written from the target in the style of the matched copy routine just before it (`s32 c = t`,
   `do { a = *s++; *d++ = a; } while (a != 0);`): 7201 -> 3355.
2. The wide-destination scan arm before the convert arm (`if (c == 0xFF) { scan } else { convert }` inside
   `if (c == 0xFF || *src == 0xFF)`); `branch_orientation` finds it: 3355 -> 900.
3. Register roles. A cursor local `d = dst;` with `return dst;` gives the cursor `$a2` but rotates `$a0`/`$a3`:
   cse.c swaps `d = dst; ret = d;` into `ret = dst; d = ret;` and combine folds the parameter pseudo into the returned
   copy, which then prefers `$a0` through the incoming-argument copy, so `c` avoids `$a0` (global.c skips a register
   another conflicting pseudo prefers). Five spellings of the two entry copies compiled identically (800). What
   matched: the parameter itself is the cursor, the returned pointer a copy saved at entry, and the convert arm walks
   that copy and resets it: `ret = dst; t = *ret; ... buf[0] = t; ret++; ... a = *ret++; ... ret = dst; *ret = 0xFF;
   dst = ret + 1; ... return ret;` (900 -> 895; with step 4's `const`: 455 -> 190 for the roles, -> 0 for the walker).
4. `const u8 *src`, as the neighbour declares it; `const_pointer_parameter` finds it: 690 -> 0 (from step 3's source).

Failed experiments that would otherwise be repeated:

- `-O1` and `-O1 -fschedule-insns -fschedule-insns2` (the brief's closer profile for the draft), `-fno-cse-follow-jumps`:
  all worse than `-O2` for the typed source.
- The order and form of the entry copies (`ret = dst; d = ret;`, `d = ret = dst;`, `t = *d` before `ret = d`, ...): 800 or
  965, never the target's roles.
- Reading the narrow source byte into a temporary before the 0 store (`a = *src++; *d++ = 0; *d++ = a;`) scored 75 better
  on the intermediate sources but was not needed for the match.
- `arm_copy_into_parameter` walks the copy with the parameter itself when the parameter is the cursor: 190 -> 170 but
  the child is unfaithful (the `0xFF` store lands past the old string); queued as a repair request.

What is controlled evidence and what is one function:

One function. The cse/combine explanation comes from passes.py's allocation table and the `.cse` dump of the
intermediate sources (verified there); that the original source had a saved return pointer is a hypothesis that fits
the target. The rewrite is queued for a builder (repair list: "Cursor local copied from a returned parameter").
