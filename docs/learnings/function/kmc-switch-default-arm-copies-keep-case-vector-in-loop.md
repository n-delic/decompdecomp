---
title: Cases a switch sends to default written as their own copies of the default arm: loop.c keeps the case-vector label in the loop (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

An N64 racing game's best-times initialiser (237 instructions, `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2`): a
`for` over 16 tracks whose body is a `switch (track)` that sets three locals (minutes, seconds, hundredths) per track,
then an inner `for` of 5 records (`copyString(rec->name, pickRandomEntry())`, a packed time word, two `randomU15() %`
steps with carries), then the same inner loop once more for a fifth table. The target's switch: `sltiu $v0, $fp, 0xf`
(cases 0..14, no subtract), the index `track * 4` as a reduced giv spilled to `0x1C($sp)` (`sw $zero` at entry, `+4` per
iteration), and the table read `lui $v0, %hi(T); addu $v0, $v0, $a2; lw $v0, %lo(T)($v0)`. Its jump table sends 0, 7,
12 and 13 to the default's own block.

The source change, and the measured result before and after (scores, the judge used):

Judged with the app's standalone judge (`fast_judge.py`), confirmed by the app (`compile_and_diff`: matched).
- m2c's draft (goto inner loop, byte-offset stores, a stray argument to a no-argument callee): 2530; the signature fixed: 2510.
- Plain C, `Rec D_8014B1A0[16][5]` with `{ u8 name[12]; u32 time; }`, `for` loops: 2070.
- The packed time computed into one local before the call (`t = (min << 26) + (sec << 14) + hund; copyString(..,
  pickRandomEntry()); rec.time = t;`, both loops, one shared `t`): 670 (decomp-repair `temporary_hoist` twice, then
  `disjoint_local_merge`, reaches it: 1505, 960, 670).
- The switch: `case 0: BODY` and `case 7: BODY` as their own arms, `case 12: case 13: default: BODY`, all three bodies the
  default's (`min = 2; sec = 0x16; hund = 0x32; break;`): 0.

Why: loop.c hoists a movable when `threshold * savings * lifetime >= insn_count` (`move_movables`), threshold
`1 + n_non_fixed_regs` with a call in the loop (59..63 here, from which moves the dump took and refused), minus 3 per
move. The case vector's label load has life 2, so it is hoisted while the outer loop has up to ~118 real insns. Then
`T + track*4` is one giv, the biv is eliminated, and the table address sits in a register. Each copied arm adds four real
insns at loop time, and jump2 cross-jumps the identical arms back into the default after reload, so the output shows
none of them. With the label left in the loop it is no invariant: only `track * 4` is reduced, the biv stays, and combine
folds the label into the load (`lw %lo(T)(reg)`). How many copies there are also matters: the first local each arm sets is
live one insn longer per arm, which sets the global.c order of the arm-set locals (`floor_log2(refs) * refs / live`).

Failed experiments that would otherwise be repeated:

- `case 0: case 7: case 12: case 13: default:` (labels only): 2548. The biv is eliminated and the frame shrinks to 0x40.
- Every case value its own copy (four copies plus default): 240, `sec`/`hund` swapped in $s0/$s1. One copy: 2548.
  Of the 30 groupings of {0, 7, 12, 13}, the 13 with exactly three identical arms in all scored 0.
- The arms written `min, hund, sec`: registers right, but the arm's own order wrong (240). Five other orders: 570..4380.
- Separate locals for the second table's minutes/seconds/hundredths: 240..295. A goto inner loop: 2878..3407.
  The counter `u8`/`s16`/`u32`, a `do while` outer loop, `switch ((u32) track)`: 2548..2958.

What is controlled evidence and what is one function:

One function. The loop.c threshold arithmetic is read from the compiler's source and the `-dL` dumps (movables moved
or "not desirable" with their lifetimes and the loop's real-insn counts). Repair request 1797942035-6944 asks for a
family that offers these copies with their count searched.
