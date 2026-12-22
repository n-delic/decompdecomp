---
title: a display-list walker's command byte compared through a u8 copy, and its w1 pointer left to loop.c (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 97-instruction N64 leaf that walks a display list two words at a time until `G_ENDDL` (0xDF), skips several command
ranges, and on `G_SETTILESIZE` (0xF2) rescales the tile's coordinates by halving loops. KMC gcc 2.7.2
`-G0 -mips3 -mgp32 -mfp32 -O2` (the function's own profile; `-O1` was 1927, no closer). The saved best (1942, m2c's
shape, 36 attempts) had every opcode right but: no `move $t4, $t0` copy, two saved registers where the target has three
(`0xDF` in `$t9` instead of `$s0`), the `!= 0xF2` path inline where the target lays the 0xF2 body as the fall-through,
the two `sra` of each halving loop swapped, and `addiu $t1, $a0, 4` first in the preheader where the target has it last.

The source change, and the measured result before and after (scores, the judge used):

Four edits, each better alone (fast_judge, the app's judge; then `compile_and_diff`: matched).

| edit | alone | chain |
|---|---|---|
| A: `if (x != 0xF2) { if (x == 0xDF) return; goto skip; } BODY skip:` as `if (x == 0xF2) { BODY } else if (x == 0xDF) return;` | 1942 -> 997 | 997 |
| B: in each `while (v < lim) { a >>= 1; lim >>= 1; }` the limit's shift first | 1922 | 977 |
| C: a `u8 cmd = op;` copy right after `op = (w0 & 0xFF000000) >> 24;`, the 0xF2/0xDF compares on `cmd` | 1260 | 225 |
| D: the follower `char *q = arg0 + 4;` (stepped `q += 8` beside the walker) dropped, reads as `(p + 4)` | 1722 | 0 |

C is what gives the target's extra register: the `u8` copy is another machine mode, so cse keeps the `move`, the compare
masks the copy (`andi $v0, $t4, 0xFF`), and with `$t4` taken the constants move into `$s0..$s2`. D: a user pointer's
init is emitted where it is written, first in the preheader; with only `p` in the source, loop.c reduces `p + 4` to a giv
of its own and puts its init after the hoisted invariants, which is the target's order. The submitted source is the same
code written plainly: a `{ u32 w0; u32 w1; }` record walked by `for (;; arg0++)`, `continue` for the skips.

Library: C is decomp-repair rule `byte_compare_narrow_copy` (#4297); B is `allocation_lever` (one loop per step);
A (`goto_forward_else` refuses a label other gotos reach, and writes the `!=` polarity, 880 at the end of the chain)
and D (`lockstep_pointer_fold` walks only `do`/`while` loops and needs the follower set from the walker itself) are
repair requests 1797932585-bf48 and 1797932585-5f7e.

Failed experiments that would otherwise be repeated:

- Statement order of the six initialisations (`grid.py`, 720 orders): 120 distinct sources compiled identically (210 at
  best); the `$t1` init stays first while `q` is a source variable.
- The `!=` polarity of edit A (`if (x != 0xF2) { if (x == 0xDF) return; } else { BODY }`): 880 where `==` gives 0.

What is controlled evidence and what is one function:

One function, matched in the app (byte-identical, 97 instructions). The per-edit scores above are measured; that cse
keeps a narrow copy because of its mode, and that loop.c's giv init goes after the hoisted invariants, are read from the
dumps' outcome, not traced in the compiler source (hypotheses).
