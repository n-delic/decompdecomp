---
title: An IDO -O1 decompressor that starts `*in < 18` and copies from 0x801 back is LZO1X, exact from its public source
kind: function
compiler: ido-5.3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 224-instruction N64 leaf, IDO 5.3 `-O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul`, called with five
arguments of which it reads four: input, length, output, a pointer to the output length, and a work buffer. The saved
best was 6751 after 100 attempts by 11 agents, and m2c's draft falls back to gotos ("Flowgraph is not reducible"). The
constants name the format: the first byte tested against 0x12 and reduced by 0x11, tokens split at 0x40, 0x20 and
0x10, zero runs worth 0xFF each, lengths plus 0xF, 0x1F and 7, distances from 0x801 and 0x4000, and `ip[-2] & 3`
trailing literals. That is the LZO1X decompressor, without its bounds checks.

The source change, and the measured result before and after (scores, the judge used):

Written from the public decompressor's shape, it was exact at the first compile (`compile_and_diff`: 0): a `while (1)`
in a `while (1)`, entered by `goto match`, `goto first_literal_run` and `goto match_next`; `register` locals in the order
op, ip, t, m_pos, then the input's end; three `*op++ = *ip++;` on one line before the literal loop.

The saved best was then taken apart. The best child of the rules at each step (`fast_judge.py`):

| edit, on top of the ones above | score |
|---|---|
| saved best | 6751 |
| `d[0] = r[0]; d[1] = r[1]; r += 2; d += 2;` -> `*d++ = *r++; *d++ = *r++;`, one line (`indexed_match_copy_postinc`) | 4961 |
| `if (*p != 0) goto L; while (p[1] == 0) ..` -> `while (*p == 0) ..` (`zero_run_lookahead_while`) | 3622 |
| `r = d; r -= (t & 8) << 11;` before the length is masked (`distance_flag_before_length_mask`) | 3047 |
| the three literal bytes before the loop, missing (`literal_run_three_bytes_first`) | 2487 |
| length and token one `register` local, in the first one's place (by hand) | 1755 |
| the first literals' own copy of the loop -> `goto` the main loop's last one (`guarded_copy_run_goto_last`) | 795 |
| three constant returns -> `return (a == b ? 0 : (a < b ? -8 : -4));` (`compare_returns_nested_ternary`) | 5 |
| an unread `s32 spare[2];` dropped (`search_frame_pad_drop`) | 0 |

The rules are decomp-repair #4382; the merge of the two locals needs liveness across gotos and is on the repair list.
The goto form reaches 0 too, so the nested `while (1)`s are not what decides the match.

Failed experiments that would otherwise be repeated:

- The saved best was a wrong program: it lost the three literal bytes, and its zero runs counted one 0xFF too few. No
  respelling of its loops could be exact. Checking a stuck decompressor against its format finds this at once.
- Several edits lose on their own from 6751: the ternary return 7893, the `goto` into the last copy 6852, the dropped
  array 6762. They pay off only near the end.
- The merged local declared in the token's place (after the match pointer) instead of the length's leaves 77 register
  rows: 685 where the right place gives 320.
- The match copies on separate lines instead of one: 320 instead of 0 in the finished function.
- Earlier agents' `-mips2` trial (7521) and larger `spare` arrays were dead ends.

What is controlled evidence and what is one function:

Every score is the app's judge on this one function. That IDO -O1 follows declaration order for `register` locals and
that as1 orders by source line is known from other entries.
