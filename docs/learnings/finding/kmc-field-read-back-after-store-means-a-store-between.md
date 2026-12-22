---
title: a field read back right after its store means another store sat between them (KMC GCC 2.7.2)
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: controlled
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags: an 80-instruction float leaf of an N64
racing game that fills a dozen `f32` fields of one record from two others (`gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2`).
The target stores a computed value and loads it straight back, `swc1 $f6, 0x18($a1)` then `lwc1 $f0, 0x18($a1)`,
while also keeping the value in `$f6` for a later use. Several more fields are read back the same way (`0x20`, `0x34`,
`0x24`, `0x28`), and the record's input field `0x10` is loaded four times.

The source change, and the measured result before and after (scores, the judge used): cse forwards a stored value
to the next read of that field only while no other store comes between them. `p->a = t; v = p->c / p->a;` therefore compiles
with no load, and the target's load means an independent store came between them in the source:
`p->a = t; p->b = p->d * 3.0f * t / p->c; v = p->c / p->a;`. Each field read after any store is a fresh load (hence `0x10`
loaded once per statement, or once per expression with no store inside it). The value kept in a register for the later use is a
local (`t`), not a field read. Every load in the target therefore marks where the stores fall in the source, and the
schedulers sink the stores (a constant `sw $zero` written first comes out among the last). With a clean rewrite whose
instructions were all the target's (2985, the fast_judge/app judge), only the statement order was left. A greedy hill climb that
moved one statement (or a value with its store) to any position, respecting reads and writes, reached 0 in seven moves.
The decisive move put the `0x1C` store between `0x18`'s store and its read (2820 -> 1645). The app's judge recorded 0.

Failed experiments that would otherwise be repeated: `statement_slide` (reach 4), `diff_guided_store_slide` (reach 8; no
child here) and the typed/stored-pair slides stall at 2890 from the same start. With all families, prove_chain stalls
at 885 (pinned 0.6.716), and the current library's children at 1930. The one long move alone is worse (4255): only a
sequence of moves gets there. The saved m2c best (hoisted temporaries, 2375) chains only to 2320. Repair list
1797939110-3730 asks for a move-anywhere search, or for the read-back load as a diff signal.

What is controlled evidence and what is one function: controlled. In the same source, `p->a = t;` directly followed by
the read gave no load, and putting either the `0x1C` store or the `s32` store `0x44 = 0` between them gave the load. The
order search is one function.
