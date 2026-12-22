---
title: A menu-list drawer's m2c offset walks with the base reassociated were while loops over s32 T[page][i], and its 0xA0/0xA5 select the inverted test's if/else (KMC GCC 2.7.2)
kind: function
compiler: KMC GCC 2.7.2 (gcc-2.7.2-kmc) -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 150-instruction N64 menu-list drawer (the function's own profile, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`), a
sibling of the menu-column printer in kmc-menu-column-guarded-offset-walk-while-subscripts.md: it picks x (0xA0 or 0xA5)
and a start y (0x5F or 0x7A) from two byte flags, then walks two zero-terminated rows of `s32 T[][7]` and `s32 T[][3]`
tables picked by a global page, centring and drawing each entry. The saved best (2463) was a searched m2c shape: guarded
`do { } while` loops over a byte offset, `*(s32 *)(off + ((page * 0x1C) + T))`, a stale copy of the page in the guard,
and `extern char T[];`.

The source change, and the measured result before and after (scores, the judge used):

The app's judge (`fast_judge.py`), scoring version 2. Written from the matched sibling's spelling (`for (i = 0;
T[page][i] != 0; i++)`, `x`/`y` as `s32` locals, the callee's `s16` parameter in its prototype): 820. The last rows were
the x select, `x = 0xA0; if (A != 0 && B == 0) { x = 0xA5; }`, made a branch-free `sltiu/negu/andi/ori` (0xA0's bits
are a subset of 0xA5's: docs/learnings/finding/kmc-subset-constant-select-default-then-arm.md). Written as the matched
`drawCursorNumber` writes the same choice, `if (A == 0 || B != 0) { x = 0xA0; } else { x = 0xA5; }`: 0, recorded by
the app (2463 -> 0). decomp-repair `likely_select_default_then_arm` already takes the 820 source to 0 in one step.

From m2c's own shape (the select already fixed, every other line as the match) the library had no path: a chain of the
current build's families reached 790. The steps, each now a rule (decomp-repair #4339):

| state | score |
|---|---|
| `if (*(s32 *)(T + (page * 0x1C)) != 0) { off = 0; do { .. off += 4; .. } while (*(s32 *)(off + ((page * 0x1C) + T)) != 0); }` | 1125 |
| `off = 0; while (*(s32 *)(off + ((page * 0x1C) + T)) != 0) { .. }` (`guarded_offset_do_while_while`, new site) | 350 |
| reads `*(s32 *)((off * 4) + ((page * 0x1C) + T))`, `off += 1` (`while_offset_element_counter`) | 60 |
| `T[page][off]`, `extern s32 T[][7]` (`symbol_row_arrays`, already there) | 0 |

Failed experiments that would otherwise be repeated:

- The x select: `x += 5` or `x |= 5` in the arm, a ternary, nested `if`s, an `if`/`else` with the `&&` test, an `s16`
  x: all 820 (the store-flag form). m2c's comma form `if (A == 0 || (x = 0xA5, B != 0)) x = 0xA0;` 650 (the 0xA0 lands
  in the wrong arm). `x = 0xA5; if (A == 0 || B != 0) x = 0xA0;` 330.
- The loops, the select fixed: the typed table in a guarded `do { } while` with an index 1539; a `for` over the byte
  offset (`off += 4` in the header) 350; a `for` with an index and byte arithmetic (`*(s32 *)(T + page * 0x1C + i * 4)`)
  60; a plain `while`/`for` over `T[page][i]` 0. The guarded do-while is what blocks the match.

What is controlled evidence and what is one function:

One function. The scores are exact-judge measurements; the select's cause is the controlled finding cited above, the
loops' (jump.c's copied exit test, as in the sibling) is read from the target and the scores, not traced in the dumps.
