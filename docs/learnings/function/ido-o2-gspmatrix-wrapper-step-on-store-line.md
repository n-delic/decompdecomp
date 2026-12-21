---
title: IDO -O2 gSPMatrix wrapper matches only with the cursor step on the stores' line
kind: function
compiler: ido-5.3 -O2 -mips3 -32 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: observation
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

A 15-instruction display-list wrapper in an N64 puzzle game (IDO 5.3; the project's default is `-O1 -mips1`, nine of
its ten nearest matched neighbours are `-O2 -mips3 -32`). It writes a `gSPMatrix` (`0xDA380003`, a data matrix's
address) to the list it was given and passes the list on, past the command, to the same next builder as the matrix
loader in `ido-o2-parameter-command-cursor-post-step.md`:

```
move  $v0, $a0            # the command's own pointer
lui   $t6, 0xda38
lui   $t7, %hi(D)
addiu $t7, $t7, %lo(D)
ori   $t6, $t6, 3
sw    $t6, 0($v0)
sw    $t7, 4($v0)
jal   next
addiu $a0, $a0, 8         # the parameter, stepped past the command, in the delay slot
```

The source change, and the measured result before and after (scores, the judge used):

The m2c draft (stores through offsets of the parameter, `next(arg0 + 8)`) was 170 under `-O1` after 50 autopilot
attempts and 110/170 under `-O2` (stores on one line / two lines): no `move`. The copy with the step
(`command_cursor_post_step`'s child) gives the `move`, but where the step goes depends on its source line, since as1
schedules by line numbers (`fast_judge.py`, `-O2 -mips3 -32`; the same at `-O2 -mips1`):

| source | score |
|---|---|
| `cmd = arg0;` / `arg0 += 8;` / stores on one line (the family's child) | 270 (`addiu` ahead of the stores) |
| the same, stores on two lines | 330 |
| `cmd = arg0;` / `arg0 += 8; <stores on one line>` | 0 |
| `cmd = arg0; arg0 += 8; <stores>` all on one line | 0 |
| `g = arg0++; g->w0 = ..; g->w1 = ..;` on one line (typed `GfxW`) | 0 (applied, `suggest` with the profile) |
| copy without a step, call given `arg0 + 1` (`++arg0` in the call) | 110 |

Applied with `suggest` (compiler `ido-5.3`, flags `-O2 -mips3 -32 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul`):
matched, score 0.

Two permuter gaps. `command_cursor_post_step` did not fire on this draft at all: the parameter is `u8 *` and m2c
passes it on as a plain `arg0 + 8`, which the family only took with a byte cast (`(s8 *)arg0 + 8`); it now reads a
plain sum on a byte pointer (not `void *`) as an offset. And its child puts the step on a line of its own (270 here):
the new decomp-repair family `command_cursor_store_line` (Rust only, RetroReversing/decomp-repair#3752) proposes the same child with the step on the
command's line and the run's stores joined onto it; its child of the draft is the 0 row above.

Failed experiments that would otherwise be repeated:

- `u32` words (`GfxW` of `u32`) under `-mips3`: 580-750 (`dsll32`/`dsrl32` around the address); keep `s32`.
- Any `-O1` spelling: the copy needs a frame home there (1182-1537).

What is controlled evidence and what is one function:

One function; the line dependence (270 vs 0 with identical statements) is a controlled pair. The matrix loader
matched with the step on a line of its own before the stores, so why the line matters here and not there is not known
(hypothesis: there a call precedes the run); the library offers both forms and the judge picks.
