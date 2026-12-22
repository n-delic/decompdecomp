---
title: An IDO -O1 sound-sequence player matched by one typed rewrite, and the m2c shapes that kept its draft in the thousands
kind: function
compiler: IDO 5.3 -O1 -mips1 -G 0
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 1331-instruction N64 sound-sequence player callback (voices of 0x2C bytes, tracks of 0x24 bytes, a command byte whose
bits say which operands follow), IDO 5.3 `-O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul`. A `nop` after each
load and locals read back with `lbu 0x56($sp)` say -O1 -mips1. The saved best was m2c's draft after a search, 12033,
with a 0xF8 frame (target 0x60).

The source change, and the measured result before and after (scores, the judge used):

`fast_judge.py`; the final source was confirmed with the app's `compile_and_diff` (0). No profile change.

The shortest route was a rewrite from the assembly, not edits of the best: records for the structure, its tracks, voices
and bank, one local per named stack slot in descending offset order, `for` loops, a `switch`, `*p->cur++`. That gave 1335
on the first compile. The two edits left:

| edit | score |
|---|---|
| typed rewrite | 1335 |
| a table read with `lhu` and stored with `sh` declared `u16`, not `s16` | 740 |
| `table[k] + (*cur << 8)` instead of `(*cur << 8) + table[k]` (the target adds the shifted byte first) | 0 |

What each m2c shape costs, by putting it back into the matched source, and the decomp-repair rule that undoes it:

| shape in the draft | score | rule |
|---|---|---|
| `t = *p; if (t == 0) { ..; return x; } else { if (t == 1) .. else ..; goto L; }` for a three-way `switch (*p)` | 6753 | `zero_one_chain_goto_join_switch` |
| a track's field as `(*(T *)((s8 *)(p + (i * 0x24)) + 0x118))` | 6170 | `deref_byte_sum_member_rows` |
| `if (n != 0) { do { ..; t = i + 1; i = t; } while ((t & 0xFF) < n); }` for `for (i = 0; i < n; i++)`, two of four loops | 4930 | `masked_byte_step_do_while_for` |
| `p = &track[i]; x = *p->cur; p->cur = p->cur + 1;` for `x = *track[i].cur++` | 3800 | `element_pointer_read_step_postinc` |
| a word's stages in temporaries, all stored at the end | 3516 | `masked_word_stages_compound` |

`$s0` in this function is only the switch's subject: a `switch` puts it there, no `register` local does. From the saved best
the rules alone go 12033 -> 8046; merging the one stack pointer m2c and the search had split into four names and folding
the `temp_*` locals gives 3324, and from there shipped families and the rules reach 0.

Failed experiments that would otherwise be repeated:

- Merging one or two of the four names of the stack pointer, or only dropping the dead declarations, is worse (5717 ->
  6302..6383): every local has a frame home, so the frame's rows move until the whole step is made.
- `&((Row *) p)[i]` plus an offset, or `(s32) p + i * 0x24 + K`, for a track's field: 4080 and 6275. Only a member array
  of the structure (`p->track[i].cur`, or a `struct { char pad[K]; Row a[1]; }` view) adds the base first (0).
- `x = *p->cur; p->cur++;` with the track indexed both times compiles the same as `x = *p->cur++`.

What is controlled evidence and what is one function:

One function. The table of shapes is controlled: each was put back alone into the exact source and its rule recovered 0.
