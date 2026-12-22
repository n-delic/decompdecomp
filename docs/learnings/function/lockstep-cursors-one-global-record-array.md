---
title: two lockstep cursors into one global are one record array the counter indexes (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
families: lockstep_cursor_index, cast_offset_records, array_element_record
---

What the function (or case) looked like and the exact compiler and flags:

A 36-instruction N64 sound-channel loop (gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2): twelve 6-byte slots, each an
id halfword and an active halfword; when the id equals the argument and the slot is active, call the stop routine,
clear the flag and set the id to -1. m2c wrote two cursors into one `extern s16 D;`, `p = &D; q = (s8 *)&D + 2;`,
both stepped `+= 3` beside a counter in a do/while. Saved best 120, and only the prologue's order differed: the target
sets the counter, then the hoisted `li $s4, -1`, then `lui/addiu $s0, &D` and `addiu $s1, $s0, 2`; ours put the -1
after the pointers.

The source change, and the measured result before and after (scores, the judge used):

Drop the cursors and index the counter into a record array declared as one:
`typedef struct { s16 id; s16 active; s16 pad; } Slot; extern Slot D[];` and `D[i].id`, `D[i].active` at every use.
120 -> 0 (app judge, recorded match). Reading of the order (a hypothesis from the behaviour, not traced in loop.c):
loop.c emits a moved invariant before the loop start first and strength reduction's giv initialisations after it, so
the pointers come after the -1 only when they are the loop pass's own givs; user cursors are set before the loop and
always precede it.

Failed experiments that would otherwise be repeated:

| from the saved best | score |
|---|---|
| one cursor, `p[0]`/`p[1]`, `p += 3` | 275 |
| index on the s16 extern, `(&D)[i * 3]`, `(&D)[i * 3 + 1]` (or as byte-offset pointer sums) | 170 |
| a record cast over the s16 extern, `((Slot *)&D)[i].active` (named or anonymous struct) | 1427 |
| a local `s16 neg = -1` (earlier agent) | 270 |

The cast form is far worse: the member read becomes `lh 2($s0)` off one giv, where the declared array gives the
target's second pointer (`addiu $s1, $s0, 2`) and its own step. So the declaration itself is the source difference,
not only the indexing.

What is controlled evidence and what is one function:

One function. No library family (decomprepair 0.6.1123: 77 children of 27 families on the saved best) produces the
index form or the declaration; repair request 1797901163-7cd5 asks for it, extending 1797880737-2d24, which found
record casts enough for cursors over separate arrays.
