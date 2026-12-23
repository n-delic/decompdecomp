---
title: KMC GCC 2.7.2 -O2: a return in each arm of the final else-if, a counter reused for a constant, a join call copied into the arms
kind: function
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-23
---

A 372-instruction N64 menu handler, `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2` (the function's own profile, no
change). On its first call it places a slot object for each of 42 ring slots per player (a `f32[3]` position and an
identity basis passed by address), flags each player's slot trees and refreshes nine HUD objects; on later calls it
draws a centred menu (a column of strings from a `char *T[][3]` table, then fixed lines) and reads two buttons into a
result global. The saved best (9346) had the wrong frame and an `lbu` where the ring slots are 8-byte records read with
`lw`.

Judged with the app's judge (`fast_judge`, confirmed by the app's `compile_and_diff`: matched):

- a typed rewrite from the target: `RingSlot { s32 used; s32 pad; } gSlotRing[]`, the tree tables as
  `TreeRec D[][4]` (the target steps 0x110 per player and 0x44 per tree), a 64-byte HUD record pointer, the string table
  `char *D_800B304C[][3]`, `s16 getCenteredTextX(char *, s16)` (the target extends the column with `sll`/`sra`), and
  `f32 pos[3]` declared before the basis: 9346 -> 3532 at the first compile.
- the saved best's nested opening test (`if (n >= 2) { if (A) { v = B; if (v) {..} } } else { v = A; if (v) {..} }`)
  in place of a ternary, and `[i][j]` for the trees: 1837.
- the frame (0xa0, target 0xb8): `f32 basis[15]` or an unused 24-byte pad declared after the last local: 1810. GCC's
  frame grows upward, so the slack goes after the arrays the calls take by address. (Repair list 1797986344-84fa:
  `frame_padding_repairs` skips drafts that declare arrays.)
- the column constant written into the player loop's counter, `i = 0xA5;` (not a fresh `x`): 1645. With a local of its
  own set once to a constant, combine knows its sign bits and the second `(s16)` conversion after the loop becomes a
  copy; the target keeps it in `$s5`, the counter's register, and extends it again. decomp-repair's `scalar_storage_reuse`
  offers this (it picked `j`, 1535; the counter `i` is the source's).
- one `j` for the inner loops, the HUD loop and the menu index: 1460 (`loop_role_rename` + `disjoint_local_merge` reach
  the same from the library).
- the call after `if (A) { f(P); s = Q; y += 10; } else { s = R; } f(s);` copied into both arms: 905. cse then keeps the
  converted column through each arm (the target converts once for three calls) and loses it at the next join, where the
  target converts again (decomp-repair `call_into_each_arm` does this).
- `return 0;` at the end of both arms of the final `if (..) { G1 = -1; G2 = 0; } else if (..) { G1 = 1; G2 = 0; }`: 0.
  The return value is then set in each arm's own block, so the first scheduling pass puts `$v0 = 0` above the stores
  before allocation: the stored constant takes `$v1` and reorg fills the tests' delay slots with `move $v0, $zero`, as
  the target has it. Either return alone is worse (1150, 1130); `else if` can stay. decomp-repair rule
  `else_if_chain_arms_final_return` (#4751).

From the 1810 state with the last two edits applied (885), prove_chain reaches 0 by itself: `loop_role_rename` (90),
then `disjoint_local_merge` (0).

Failed experiments: `s16 x`, `u16 x`, an unprototyped callee and `(s16) x` casts at the calls all left 1837 (the
constant is known through its single set); the call kept after the join with `y += 10` moved into the arms (905, the
same as the copy); a `r = -1 / r = 1 / else return 0;` tail with one store pair after it (2500).

This is one function; each step's score is the exact judge's.
