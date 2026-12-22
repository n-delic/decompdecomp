---
title: IDO -O2 text drawer on a returned display-list cursor, written from the SDK's texture rectangle or repaired from m2c's draft in six steps
kind: function
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 138-instruction N64 text drawer: it takes a display-list cursor and a string, writes a primitive colour and a texture packet, then for each
character looks up a glyph and writes one `gSPTextureRectangle` (`0xE4`, `0xE1`, `0xF1`), moves the pen (a newline or a right edge resets
it) and returns the cursor. The project's default is `-O1 -mips1`, where the saved best stood at 6550 after 100 attempts. The target hoists five
globals' addresses into `$s1`..`$s7`, fills slots with `bnel` and has no `nop` after its loads: `-O2 -mips2`. The best tuned under `-O1` scores
9341 there, m2c's plain draft 3915.

The source change, and the measured result before and after (scores, the judge used):

A rewrite from the SDK's macros on a typed packet and glyph record was judged 50 at once (`fast_judge.py`), and 0 with one more edit, then 0 in the app:

```c
{ Packet *g = gfx++; g->w0 = 0xE1000000; g->w1 = (((T[i].s << 5) & 0xFFFF) << 16) | ((T[i].t << 5) & 0xFFFF); }   /* one line a packet */
penX = startX;      /* was after penY += 16: 50 -> 0, in both arms */
penY += 16;
```

What each choice is worth, undone alone in the exact source:

| undone | score |
|---|---|
| a local cursor copied from the parameter | 1030 |
| a local string pointer copied from the parameter | 1015 |
| the colour word's top channel without its mask, `r << 24` | 380 |
| packets on three lines each | 340 |
| S folded to `s << 21` | 120 |
| T written before S | 55 |
| pen Y stepped before pen X is reset | 50 |
| byte cursor stepped by 8, `s32` words, guarded `do`, string literal for the table's symbol | 0 |

From m2c's draft, each step made by the library and better than the last: the packets (`m2c_packet_run_param_cursor`) 3915 -> 2020,
`parameter_copy_drop` 1520, the walked byte (`string_walk_byte_reread`) 1220, the SDK's masks and word order (`gbi_packet_macro_words`) 135, `v = G + 8; G = v;
if (v >= L)` as `G += 8; if (G >= L)` (`global_masked_step_tested`) 50, `identical_statement_comove` 0.

What failed on the way, so nobody repeats it:

- Tuning the best that was searched under `-O1`: its pointer locals to the globals (`p = &G; *p`) alone cost about 5,500 points at `-O2`, which hoists the addresses itself.
  `single_use_inline` then `preheader_local_inline` do take them out (5686 -> 0 on the exact source with them put in).
- Judging the word order before the masks: from the draft with the packets, cursors and byte repaired (1220) the masks alone give 880, with the order 135.

What it says about the compiler (or "one case, not a rule"):

A mask that changes nothing (`(r & 0xFF) << 24`, `((s << 5) & 0xFFFF) << 16`) leaves no `andi` but takes a temporary, so every later `$tN` moves on by one; seen
before on byte loads, here on word globals and a halfword too. `-O2` numbers temporaries in statement order, so two independent stores in an arm show their order
only in the registers.

The guard or repair that came out of it (`families: a, b` names the library families that write this fix, so the brief can say what to run):

families: m2c_packet_run_param_cursor, string_walk_byte_reread, gbi_packet_macro_words, global_masked_step_tested, parameter_copy_drop, identical_statement_comove

decomp-repair #4388. Still missing, on the repair list: `gbi_macro_commands` for a cursor passed by value whose offsets span packets (1795 -> 0).
