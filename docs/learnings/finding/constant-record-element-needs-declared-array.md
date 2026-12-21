---
title: a word of a constant record element, T[1].text[i], needs T declared as the record array, not a cast (SN GCC 2.7.2)
kind: finding
compiler: SN GCC 2.7.2 (sn-n64-272-0006) -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: controlled
date: 2026-12-21
---

What the function looked like: a 154-instruction N64 menu text refresh that formats four strings with `sprintf`. It
reads one global table of 0x34-byte records at constant elements, each with an array of five words indexed by a
global. The target keeps the whole offset in the load (`addu $v0, $a1, $s0; lw $a0, 0xa0($v0)`), and reads the pointer
members off the same base (`lw $v1, 0xcc($s0)`).

The source, exact (the app's judge; the app saved it as the match with a per-function profile):

    typedef struct { s32 unk0; char *text[5]; s32 pad[6]; Setting *setting; } Entry;
    extern Entry T[];
    n = T[3].setting->value;
    sprintf(T[3].text[gIndex], "%s%s", ...);

Undoing one aspect at a time from that source:

- `T` declared `extern char T[];` (or a scalar, its address cast) and read as `((Entry *) T)[3].text[gIndex]`: 2735.
  Ours then computes the element's address first (`addiu $a1, $a1, 0x34; lw $a0, 4($v0)`).
- another table's row read as `*(s32 *)((i * 4) + ((g * 0x14) + D))` instead of `D[g][i]` with `extern char *D[][5];`: 1000.
- the float pool word read as an extern global instead of written as the literal: 215.
- plain one-row pointer tables read as `*(s32 *)((i * 4) + D)`, or the value assigned inside the call: 0, no difference.

The saved best was 4800 under SN build 0004 at `-O1`, a wrong build. The plain rewrite had every instruction right on its
first compile under 0006 at `-O2`, and scores 7440 under 0004.

From the m2c draft the padded view `((struct { char pad[0xA0]; s32 m[1]; } *) T)->m[i]` also keeps the offset in the
load. It must be used at every site: with two sites left as `((i * 4) + T)` plus an offset, only the operand order of the
`addu` and the order of the first two `lui` differ (30 -> 0). decomp-repair `scaled_index_word_row_member` (a rule)
writes all of them; with `symbol_row_arrays`, `field_struct_view` and `float_literal_global` the clean draft goes
1335 -> 1090 -> 1075 -> 215 -> 0.

Controlled: the four undo tests above. One function: the rule about the declaration, read from these compiles and not
from the compiler's source.
