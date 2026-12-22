---
title: A loop bound read through p - K, a halfword row table declared as rows, and a guard compared with the zeroed counter (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 71-instruction N64 track-length sum, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2` (the project's profile, unchanged).
It zeroes two float totals, then for each track segment stores a float (from a helper that takes the halfword of this
0x50-byte row and of the next segment's row) into a 0x50-byte stride table and adds it to one total or both. The target
takes `&count` into `$v1`, reads the count at `0($v1)` for the entry `blez`, and then, after the branch, sets
`$s4 = $v1 - 6`, `$s1 = $v1 + 0x50` and the row offset `$s2 = 0`. In the loop it reads the limit at `0($s4)` and the bound at
`6($s4)`. It reads each row's halfword as `lui; addu offset; lh %lo(rows)` and keeps a 0x30-byte frame with an unused 8-byte
slot. The saved best (1296) had `tbl[-3]` and `*tbl`, `extern char rows[]` read `*(s16 *)(rows + off)` and
`*(s16 *)(rows + g(i) * 0x50)`, and `if (*tbl > 0)`.

The source change, and the measured result before and after (scores, the judge used):

All scores are the app's judge (`fast_judge.py`), and the final one was confirmed with `compile_and_diff` (matched).
1. The limit and the bound through a pointer of their own, `lim = tbl - 3;` at the top of the guard's block, read as
   `lim[0]` and `lim[3]`: 1296 -> 781. loop.c hoists the user pointer's sum and cse reads the bound at 6 from it. The same
   addresses as `(tbl - 3)[0]` and `(tbl - 3)[3]` without the local change nothing (642 -> 642 in the later state).
   decomp-repair rule `negative_element_base_local` (#4257).
2. The row table declared as rows, `typedef struct { s16 a; char pad[0x4E]; } Slot; extern Slot rows[];`, read as
   `rows[i].a` and `rows[g(i)].a`: 642 alone, 14 with step 1. `extern s16 rows[][40]` with `rows[i][0]` is the same (14).
   The library reaches it by `counter_companion_repairs` (`off` becomes `i * 0x50`: 781 -> 1076, uphill) and then
   `linear_subscript_view` (14). The uphill pair is repair request 1797926981-74e6.
3. The entry guard written as the counter's own compare, `i = 0; if (i < *tbl)` for `if (*tbl > 0)`: 14 -> 0. The compare
   of two registers expands to `slt` into a pseudo. cse folds `i` to 0, combine makes the branch `blez`, and reload still
   gives the dead pseudo a stack slot, which is the target's 8 extra frame bytes. `if (0 < *tbl)` stays at 14.
   decomp-repair `zeroed_counter_guard` (in the library already).
Together: 1296 -> 0, and the three edits each also help alone from the saved best (781, 642, 1294).

Failed experiments that would otherwise be repeated:

- Any cast of `char rows[]` instead of the declaration: `((struct { s16 a; char pad[0x4E]; } *) rows)[i].a`,
  `(*(union { s16 a; char b[0x50]; } (*)[]) rows)[i].a`, `*(s16 *)((struct { char b[0x50]; } *) rows)[i].b`,
  `((s16 (*)[0x28]) rows)[i][0]`, `extern s16 rows[]` with `rows[i * 40]`, and `extern char rows[][0x50]` with
  `*(s16 *)rows[i]` all score 1076. loop.c then hoists `&rows` into a saved register (`lh $a0, 0($s2)`).
- A `for` loop instead of the guarded `do`: the frame comes out right (the copied entry test's `slt` pseudo takes the
  slot), but the user pointers' sets land before the `blez` (665). With the float table indexed from `tbl` the giv
  starts at `tbl` with the 0x50 in the load's offset (715). Every spelling of that index scores the same.
- Indexed from the symbol (`((FRow *)((char *)&count + 0x50))[i].f`), the giv starts at `sym + 0x50` and cse2 rewrites
  it from `$v1`. With the `for` loop that is 60, and the last rows are `i = 0` before the `blez` rather than in its delay
  slot. No position of `i = 0` among the entry statements moves it (all 60): reorg filled the slot from the fallthrough.
- The guarded `do` with every user pointer but `i = 0` inside the guard: 74 (the frame is 8 short again).

What is controlled evidence and what is one function:

One function, a verified match. Steps 1 and 3 are the library's children, checked by the exact judge on this function.
That the declaration and not the spelling decides the row reads agrees with requests 8aa2 and 7669 on two other
functions of the same game.
