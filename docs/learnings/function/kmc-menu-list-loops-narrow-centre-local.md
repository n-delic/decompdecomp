---
title: A menu drawer's text-list loops: pre-tested, with the centre x an s16 local set before each loop (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags: a 307-instruction N64 menu drawer (KMC GCC
2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2`, the project's own profile). It has an `arg == 3` teardown, a one-time setup
call behind a 0..2 range test, and an endless draw loop over one page table of six string pointers (stride 0x18). It
ends with a `switch` of three cases, one per table of three pointers (stride 0xC). Each case draws its strings
centred: `applyValueByMode(getCenteredTextX(T[page].s[i], cx), (s16) y, T[page].s[i]); y += advance();`. The saved
best was m2c's draft (5600): byte-offset reads, guarded `do { } while` loops, a stray `for (;;) { ... continue; break; }`
and the argument written as `0xA00000 >> 0x10`. In the target that argument is `lui $s3, 0xa0` in each loop's
preheader and `sra $a1, $s3, 16` in the body.

The source change, and the measured result before and after (the app's judge-worker; 0 confirmed by `compile_and_diff`):
1. A typed rewrite from the target, with the conventions of a matched sibling (`drawMenuEntries`: unprototyped
   callees, `(s16) y`, an `s16` centre local): records `typedef struct { s32 s[6]; }` / `[3]` for the tables, a
   `switch` for both the 0..2 range test and the three-way dispatch, and `while (1)` for the draw loop. 5600 -> 4270.
2. The loops pre-tested (`for (i = 0; T[page].s[i] != 0; i++)`) instead of `if (T[page].s[0]) { i = 0; do .. while }`.
   Each guarded do-while left the frame 8 bytes smaller (0x38 against 0x50 for three of them, which confirms the
   "pre-test loop keeps 8 frame bytes" hypothesis in SKILL.md). It also reloaded `gMenuPage` at the loop top, where
   the target reuses the exit test's load. decomp-repair `guarded_offset_do_while_while` does it (2862 -> 0 with the
   other edits).
3. `cx = 0xA0;` set right before each loop, beside `y = ...;` (1738 -> 0 with the other edits). Set outside the body,
   cse1 can't fold the `s16` extension inside the loop. loop.c hoists `cx << 16`, and cse2 folds the literal into the
   hoisted value. decomp-repair `loop_shifted_literal_narrow_local` (rule, #4615) writes it from m2c's form.
Both edits together from the typed rewrite: 4431 -> 1738 -> 0, and the library's two rules reach that chain.

Failed experiments that would otherwise be repeated: one `s16 cx = 0xA0;` at the function's top (1260: the literal
lives in a saved register across the function, and the per-loop `lui` disappears); the m2c literal
`0xA00000 >> 0x10` or a plain `0xA0` (`li $a1, 0xa0`). Equally exact: `(-(gMenuPage == 3) & 7) | 2` or the ternary
`gMenuPage == 3 ? 7 : 2`, `while` or `for`, `(s32) cx` or `cx`.

What is controlled evidence and what is one function: one function. The edit contributions were measured on it by
reverting each edit from the exact source. No scaffolding: the final source is plain C.
