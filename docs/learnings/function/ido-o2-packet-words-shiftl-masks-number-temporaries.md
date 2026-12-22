---
title: IDO -O2 display-list state reset, the SDK macro's byte masks number the temporaries though no andi is left
kind: function
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 90-instruction N64 leaf that fills eleven fields of a global record with defaults, appends six two-word display-list
commands built from those fields to the cursor it takes and returns, and copies the record to a second global. The
project's default profile is `-O1`, where the saved best stood at 3765 and had lost most of the stores. The target has
no `nop` after its loads, a new pointer register per packet (`move $v1, $a0; addiu $a0, $a0, 8`) and the record's
address kept in `$t0`: `-O2 -mips2`. An earlier attempt kept under that profile was at 2110.

The colour word loads four `u8` fields (`lbu $t3; sll $t4, $t3, 24; lbu $t6; sll $t7, $t6, 16; lbu $t1; sll $t2, $t1, 8;
lbu $t6`): each load skips one or two temporary numbers that nothing in the code uses.

The source change, and the measured result before and after (scores, the judge used):

`fast_judge.py`, then the app: 0. From the 2110 attempt (one pointer `p` for all packets, the first word in a local):

```c
{ E *p = gfx++; p->w0 = 0xD9000000 | (~G.mode & 0xFFFFFF); p->w1 = 0; }                  /* was: v = ...; p = gfx++; p->w0 = v; */
{ E *p = gfx++; p->w0 = 0xFA000000;
  p->w1 = ((G.r & 0xFF) << 24) | ((G.g & 0xFF) << 16) | ((G.b & 0xFF) << 8) | (G.a & 0xFF); }   /* was: no masks */
```

| edit | score |
|---|---|
| attempt kept under -O2 -mips2 | 2110 |
| a pointer per packet (block scope or `p_1` .. `p_6`, the same) | 855 |
| the first word's local written where it is stored, alone | 2270 |
| the four masks alone | 2270 |
| pointers and the local | 375 |
| pointers and the masks | 680 |
| all three | 0 |
| all three, the last channel left unmasked | 305 |

`(u32) (((u32) (v) & 0xFF) << s)`, the full `_SHIFTL`, and the short form above are both exact.

The library had the first step (`local_web_split`, 2110 -> 855); decomp-repair rule `gbi_packet_macro_words` (#4276)
writes the other two in one child (855 -> 0).

Failed experiments that would otherwise be repeated:

- `prove_chain --families all` from 2110: 855, then `parameter_read_scope` (a `do { } while (0)` round the first cursor
  step) 320, `assignment_at_use` 305, where the cap of 400
  judged variants stopped it. The wrapper stands in for the inlined word: with the masks added to it
  the score is 775, not 0, and a further search was at 110 when a cap of 700 stopped it.
- A pointer local for the record (`g = &G`) instead of the global itself: 620 against 375, the last field read again
  through its own `lui`.

What is controlled evidence and what is one function:

One function. That the masks alone renumber the temporaries, without an instruction, is controlled here (375 against 0
on otherwise identical source) and agrees with
docs/learnings/finding/ido-redundant-byte-masks-number-temporaries.md. So under IDO, when only `$tN` rows are left from
a run of `lbu`/`sll` on and the target's numbers skip, write the packed word as the SDK macro does.
