---
title: Byte cursors m2c starts at &G of scalar s16 externs, stepped by 2 beside a counter, are the globals declared as arrays and indexed (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 55-instruction N64 leaf (a bounding box over a vertex list) under the project's profile, KMC GCC 2.7.2
`-G0 -mips3 -mgp32 -mfp32 -O2`. It sets three `s16` minimums to `0x7FFF` and three maximums to `-0x7FFF`, then for
each of `D_8016D184` (a `u16` count) vertices of three `s16` coordinates updates them. The target's signs: the count
loaded once and copied (`move $t3, $a0`) before the outer loop, the two table addresses built before the stores
(`lui $a1; addiu $a1; ... sh $v0, 0($a1)`) and copied (`move $t5, $a1; move $t4, $v1`) before the outer loop, and a
0x18 frame in a leaf with no stack use. m2c wrote char cursors started at `(char *) &D_800EC8CC` and
`(char *) &D_800F5F48` (scalar `extern s16`), stepped by 2 beside the inner counter; the saved best (555) kept them
as `__base_` pointer locals.

The source change, and the measured result before and after (scores, the judge used):

The app's judge (`fast_judge.py`, confirmed with `compile_and_diff`):

    extern s16 D_800EC8CC[];  extern s16 D_800F5F48[];   /* the [1] and [2] elements stay their own scalars */
    D_800EC8D0 = 0x7FFF; D_800EC8CE = 0x7FFF; D_800EC8CC[0] = 0x7FFF; /* same for the maximums */
    for (i = 0; i < D_8016D184; i++) {
        v = &D_801531A8[i * 3];
        for (j = 0; j < 3; j++) {
            if (v[j] < D_800EC8CC[j]) D_800EC8CC[j] = v[j];
            if (v[j] > D_800F5F48[j]) D_800F5F48[j] = v[j];
        }
    }

| from the m2c shape (scalar externs, char cursors, guarded do-whiles) | score |
|---|---|
| m2c shape | 2147 |
| the cursors as `(&D)[j]` with the externs kept scalar | 1992 |
| externs declared `s16 D[]`, `D[j]`, the stores `D[0] = K` | 627 (652 with typed `s16 *` row pointer) |
| then the library: `constant_local`, `counter_companion` | 120, 0 |
| by hand instead: `for` loops (frame 0x10 -> 0x18), the count read in the test | 150 |
| row pointer `v = &D_801531A8[i * 3]` instead of `v += 3` | 30 |
| `v[j] > D_800F5F48[j]` for `D_800F5F48[j] < v[j]` (`comparison_sides`) | 0 |

Why the declaration decides it (from the diffs; the pass is a hypothesis): with a scalar `extern s16 D;` the store
`D = K` is `lui $at; sh %lo(D)($at)` and the loop's `&D` is a separate constant; with `s16 D[]` and `D[0] = K` the
store's address is the SYMBOL_REF the loop's giv starts from, cse shares the register, and once loop.c hoists the
inner giv's start out of the outer loop, the rerun of cse writes it as a copy of that register: the target's
`move $t5, $a1`. The count read in the `for` test (`i < D_8016D184`) is hoisted the same way and gives `move $t3, $a0`.

Failed experiments that would otherwise be repeated:

- A local count (`n = D_8016D184; for (i = 0; i < n; i++)`): 570, `beqz` for `blez` and no copy.
- A `static inline` helper taking the two tables and the count (the copies looked like parameter copies): 2645.
- Pointer locals `mn = &D_800EC8CC` walked or indexed: 382 (do-while) to 680 (`for`).
- All three elements as one `s16 D[3]` array (`D[2]`, `D[1]`, `D[0]` stores, the row read `D_801531A8[i * 3 + j]`):
  cse relates `D + 4` to the loop's base (`addiu $t6, $a1, -4`), 3385; the `[1]`/`[2]` stores stay their own symbols.

What is controlled evidence and what is one function:

One function. The library already has every later step (`constant_local`, `counter_companion`, `comparison_sides`,
`relational_operand_mirror`); the declaration change is decomp-repair request 1797915265-345a (extend
`symbol_cursor_counter_index`, scalar sibling of 1797901163-7cd5).
