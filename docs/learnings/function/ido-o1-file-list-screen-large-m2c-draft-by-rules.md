---
title: IDO -O1, a 5608-instruction screen matched from m2c's draft by eight mechanical rewrites (85307 -> 0)
kind: function
compiler: IDO 5.3 -O1 -mips1
evidence: verified
date: 2026-12-22
---

A 5608-instruction N64 file-list screen (`ido-5.3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul`): 120 text
draws, a 13-case `switch` through a jump table, all its state in word globals. The saved best was m2c's draft (85307) and
several sessions had released it as too large. It has no hard part: every idiom repeats dozens of times, so one regular
rewrite over the whole draft fixes each. A script that did them all judged 20007 at its first compile; three more edits
(`for` loops, the high byte first, two stores exchanged) gave 9410, 6170 and 0.

The rewrites, in the order the decomp-repair rules run from the draft, with the app's judge after each:

| rewrite | rule or family | score |
|---|---|---|
| `unset_f5 <= (f64) x` is `(f64) x >= 1.0` (the constant's two `mtc1` are apart) | `unset_double_one_compare_ge` | 85012 |
| `t = G + f(..); G = t; g(.., t, ..)` is `G += f(..); g(.., G, ..)`, some 130 temporaries at once | `global_step_temp_read_back` | 28231 |
| `G = 0; do { ..; G += 1; } while (G < K);` is `for (; G < K; G++)`, twice (nested) | `global_counted_do_while_for` | 26606 |
| `p[1] \| (p[0] << 8)` is `(p[0] << 8) \| p[1]` | `byte_pair_high_byte_first` | 26156 |
| `f(.., (u8) G, ..)`, `A[i] = (s8) G;` without the casts | `word_global_low_byte_cast_drop` | 20095 |
| a word held for two bit tests, read in both | `m2c_temps_written_in_place` | 19880 |
| `if (!(G & 1)) { ..; return; } else { B }` is `if (G & 1) { B } else { ..; return; }` | `short_returning_arm_last` | 4074 |
| the tail call every `switch` arm jumps to, moved after the `switch` | `switch_inner_tail_label_after` | 2884 |
| `M2C_FIELD((sp + i), s8 *, 0x68)` through `u8 sp[256]` is the buffer `sp68` indexed | `m2c_sp_indexed_frame_byte` | 2884 |
| holes between the homes padded, and three unused words below the lowest | `ido_sp_frame_gaps`, then by hand (repair list) | 0 |

What decides each, seen in the listing (not checked in the compiler's source):

- A stored global stays in its register to the end of the block, so naming it again costs a `move`, not a load
  (`sw $t2, %lo(G)($at); or $a2, $t2, $zero`). A do/while on a global loads the counter again before its test (`lui; lw;
  nop; slti`); a `for`'s step and test share the register.
- A `lw $a2, %lo(G)($a2)` with no `andi` means no narrowing cast, whatever the callee's parameter is.
- The frame's unused words are part of the match: 0x4C - 0x38 is five words, but only a pad of three or four gives the
  target's frame, not five.

Failed: swapping the bytes, flipping the arms or typing the records first, on the untouched draft, are all worse alone
(86431, 86027, 88622); typed records for the tables and the controllers changed no instruction once the temporaries were
gone. Of the library's rules before these, none improved the draft.

Verified: the app's judge accepted the source (0), and the rules' own chain, with the last pad, also judges 0. One function;
the matched source relies on an unused local, `s32 pad[3]`, for its frame.
