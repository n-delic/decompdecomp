---
title: IDO's as1 schedules by source line, so stores sharing a line are ordered by the scheduler and separate lines keep their order
kind: finding
compiler: ido-5.3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-16
---

What the function (or case) looked like and the exact compiler and flags: a 70-instruction N64 quad-vertex writer (a
puzzle game, IDO 5.3 `-O1 -mips1 -G 0`) that stores eight halfwords `p[+0,+2,+0xA,+0xC,+0x14,+0x16,+0x1E,+0x20]` from
`a2 +/- t1` and `a3 +/- t1`. ugen numbers the value registers round-robin in statement order (`$t7,$t8,$t9,$t6`), and
the target stored +2, +0xA, +0xC from `$t8, $t9, $t6` but computed `$t6` (+0xC) before `$t9` (+0xA). The saved best
(25) had the three stores on one line in the order +0xC, +0xA, +2: the right instructions, two registers exchanged.

How the cause was found, by the compiler's own stages: `cc -S` with the function's flags stops after ugen (the
unscheduled code, with `.loc` lines); `cc -c` of that `.s` reproduces the compiled object byte for byte, so as1 is
the scheduler. Deleting only the `.loc` lines from the `.s` changed as1's order (the stores came out +0xA, +0xC, +2).
So as1 reads line numbers: instructions from separate lines keep their line order when the scheduler has a free
choice, and those of one line are ordered by its own priorities (here the value whose register is rewritten soonest
afterwards first). The rule for one line is a hypothesis read from the output; as1 has no source.

The source change, and the measured result before and after (scores, the judge used: the app's, fast_judge.py, then
compile_and_diff):
- stores in offset order, one per line: 60 (the +0xA value computed before +0xC);
- every split of `temp_a3 = ..; p[0] = ..; p[2] = ..; p[A] = ..; p[C] = ..;` into lines (16 layouts): exact whenever
  `p[0xA] = ..; p[0xC] = ..;` share a line and `p[2]` does not join them (with it: 30);
- the match: `+2` on its own line, then `*(p + 0xA) = ..; *(p + 0xC) = ..;` on one line (25 -> 0).
From the one-per-line form decomp-repair `same_line_store_reverse` already finds it (60 -> 0 in one step); from the
saved best no family took the joined line apart (`prove_chain --families all`: 400 children, none below 25), so the
new `same_line_run_offset_layout` writes a line of stores through one base in offset order (and in its source
order) over every split into lines.

Failed experiments that would otherwise be repeated: `do { } while (0)` fences around any subset of the three stores
(60 every time: at `-O1` they are no scheduling boundary for as1); every order of the `temp_t1`/`temp_a2`/`temp_a3`
assignments and the first store against every order of the three stores, one per line (144 candidates, best 30).
To see what as1 does with a candidate: `cc -S` (ugen's output), edit the `.s`, `cc -c` it, disassemble.

What is controlled evidence and what is one function: the `.loc` deletion is a controlled experiment on as1 (same
input, only line notes removed); the scheduling rule for one line is an observation on one function. Earlier IDO 7.1
`-O2` evidence of line-sensitive scheduling: `same_line_store_reverse` and `ido_same_line_block_collapse`.
