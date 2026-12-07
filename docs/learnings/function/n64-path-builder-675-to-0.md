---
title: n64 path builder 675 to 0 (for loops the compiler inverts, unfenced macro calls, cast-only param, function-scope s16 temp)
kind: function
compiler: sn-n64-272-0001 -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-07
---

What the function (or case) looked like and the exact compiler and flags:

A 548-instruction N64 racing-game routine (`u8 id, pos`) that builds a byte-pair path table on the stack: a switch on
a type byte, a backwards walk of another path, two reversal loops through a second stack buffer, then a copy loop
into a global table. SN GCC 2.7.2 (`sn-n64-272-0001`), `-G0 -mips3 -O1`. The saved best (675) was macro-heavy, with
hand-inverted loops (`if ((u32)n << 16) { s32 cnt = (u32)n << 16; ... do { } while (++i != (cnt >> 16)); }`).

The source change, and the measured result before and after (scores, the judge used, `fast_judge.py`, then the app):

- Copy loop `i = 0; { s16 count = n; if (count >= 0) { s32 base = ...; do { ... } while (++i <= count); } }` written
  `for (i = 0; i <= n; i++) { ... }`: 675 -> 525. GCC's own loop inversion folds `i = 0` into the copied exit test, so
  the guard is `bltz` on `n << 16` with that shift copied (`move $a0, $v0`) for the bound; the hand guard has no copy.
  decomp-repair family `guarded_do_counted_for`.
- Reversal loops as `if (n) { s16 last = n - 1; for (i = 0; i != n; i++) rev[last - i] = rows[i]; for (i = 0; i != n; i++) rows[i] = rev[i]; }`:
  525 -> 85. The outer `if (n)` makes the first guard jump past both loops (jump threading), `last` before the loops
  orders `addiu $v0, $t1, -1` before `i = 0`. A per-loop `for` without the outer `if` gave 225 (guard jumps to the
  second loop); the `(u32)n << 16` scaffolding gave 675.
- Two back-to-back `ADD(c, l)` calls (`do { rows[n].code = c; rows[n].len = l; ++n; } while (0)`) written out without
  the fence: 85 -> 70 (`n + 1` in a new register as in the target). Family `macro_call_unfence`.
- `s32 pos` read only as `(u8)pos` declared `s16 pos` (`u16` the same; `u8` 1680): 70 -> 60, the entry copies in the
  target's order. Family `cast_only_param_narrow`.
- The `(u8)pos * 2` temporary of a prefix (one macro use and one hand-written copy, each `s32 doubled = ...`)
  declared once at function scope as `s16`: 60 -> 0 (`s32` 10, block-local `left` reused 20). Family
  `block_local_function_scope` (extended: a macro used once beside a hand copy, bodies with one-line `#define`s, an
  `s16` sibling).

Failed experiments that would otherwise be repeated:

- Reordering the prefix stores, `u8`/`s16` block-local temporaries, a named `9` constant: no change (60).
- `s32 id` with a `u8` copy: 2147. `u8 pos`: 1680.
- `rows[n+1]` / `n += 2` for the two appends: 745; a staged `m = n + 1`: 230.

What is controlled evidence and what is one function:

One function; each step was judged alone on the previous step's source with the app's judge, and each family
reproduces its step's score from that source (`decomprepair propose --only <family>`).
