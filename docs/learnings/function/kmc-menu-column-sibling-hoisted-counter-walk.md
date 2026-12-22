---
title: A menu printer matched at once from its matched sibling's C; its m2c walk set the counter before the guard (KMC GCC 2.7.2)
kind: function
compiler: KMC GCC 2.7.2 (gcc-2.7.2-kmc) -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 173-instruction N64 menu-column printer (the function's own profile, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`),
saved best 3059 (m2c's draft with byte-offset walks, K&R prototypes, `s16` running `y`, `0xA50000 >> 0x10`). It is the
224-instruction printer of kmc-menu-column-guarded-offset-walk-while-subscripts.md without its last block: two walks over
zero-terminated `s32 T[][4]` and `s32 T[][5]` rows picked by the page global, centred at x = 0xA5, then two right-aligned
entries. `neighbours.py` listed that sibling first (87% similar, same globals).

The source change, and the measured result before and after (scores, the judge used):

The sibling's matched C with its tables renamed and resized (`D[][4]`, `D[][5]`) and its last block dropped was exact on
the first compile (3059 -> 0, app judge). Ablations from the match (`fast_judge`, one edit undone each):

| undone edit | score | does the library get back? |
| --- | --- | --- |
| m2c's `(-(c) & 7) \| 1` for the `?:` arguments | 0 | (no change) |
| K&R prototypes for the callees | 1781 | yes: call_argument_width_local, narrow_accumulator_widened_cast_args |
| `s16 y` | 910 | yes: narrow_widening |
| literals for `x` (`0xA5`, `0x9B`, `0xAF`) | 1498 | to 200 only: register_constant_base writes `x` and `x - 0xa` but leaves `0xAF` (`ori $a0, $s4, 0xA` in the target) literal; `x \| 0xa` is 0. Repair request 1797949252-00a7 |
| first walk as `i = 0; if (T[g][0] != 0) { do { .. } while (T[g][i] != 0); }` | 924 | to 830 only (uncapped): guarded_offset_do_while_while took the counter set inside the guard only. decomp-repair #4397 adds the site; its child is 0 |
| `for` with `*(s32 *)((char *)T + g * 0x10 + i * 4)` | 30 | |
| `for` over a byte offset `i += 4` | 90 | |

Failed experiments that would otherwise be repeated:

- Moving `i++` after the call-result accumulate inside the guarded do-while: still 924; the loop form (a `while`/`for`
  whose exit test GCC copies), not the step order, is what the target has.
- prove_chain from the plain best (3099) stops at 2904 after `char_table_word_read` with the 400 cap; the walk and the
  prototypes need several steps at once from there.

What is controlled evidence and what is one function:

One function. The table is controlled ablation: each row undoes one edit of the exact source and is judged by the
app's judge. Lesson for searches: on a menu-family function of this game, try the matched sibling's C (renamed
tables, dropped blocks) before any spelling search; repair request 1797948931-b617 asks for that transplant as an app
lane.
