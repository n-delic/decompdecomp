---
title: an inner loop's global bound read into a local each outer pass, and a flag reset written below the exit break
kind: function
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-07
---

What the function (or case) looked like and the exact compiler and flags: a 327-instruction N64 cursor picker
(KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2 -g`). Eight 24-byte tables are copied to the stack (`T tK = D_...;`,
`T` = `struct { s16 v[6][2]; }`), then a `do { } while (i < 2)` loop picks `v = tK.v[cur][i]` through a `switch` on the
second argument, leaves on `v == -1`, and scans the players (`for (j = 0; j < gNumPlayers; j++)`) for a clash, setting a
`u8` flag. The target reloads `gNumPlayers` once per outer pass (`lbu` before the inner loop) and tests the inner loop's
entry against a saved register holding 0 (`slt $v0,$s4,$a2`).

The source change, and the measured result before and after (scores, the judge used, fast_judge = the app's judge):
- The saved best (one `T t[8]` array, `int` flag, pointer per arm): 7465. Separate `T` locals, `v = tK.v[cur][i]` in every
  arm, a `u8` flag and `break`s: 1200. With the global in the inner test, loop.c moves the `lbu` to the inner loop's
  preheader and then out of the outer loop ("savings halved since already moved") with the whole `0 < gNumPlayers` test.
- `n = gNumPlayers; for (j = 0; j < n; j++)` with `u8 n`: 50. Only `$a2`/`$v1` swapped between the bound and `j`.
- `if (v == -1) break;` above `conflict = 0;` (the reset was above the guard): 0. The app recorded the match.
  decomp-repair `loop_bound_break_sink` proposes both edits (`loop_bound_named_global`, `break_guard_assignment_sink`
  and the two together, `loop_bound_break_sink`); `loop_bound_global_local` only handles `D_` globals and
  `exit_guard_assignment_sink` only `return` guards, so neither fired.

Failed experiments that would otherwise be repeated: `volatile u8 gNumPlayers` (420: reloaded every inner pass);
the outer loop as `goto`s (10682); `while` inner loop (1495); a `for (i...)` outer loop (1200, same code); an `s32`
flag (675, loses the target's `andi 0xff`); `j` as `s32`/`u8`/`u16` and other `n` types (50 to 1605).

What is controlled evidence and what is one function: one function; the loop.c behaviour (an invariant load already
moved once is moved again from the outer loop) is read from the `-dL` dump of this function, not a controlled test.
