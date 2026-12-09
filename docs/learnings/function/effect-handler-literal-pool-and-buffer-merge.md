---
title: effect handler literal pool and buffer merge
kind: function
compiler: sn-n64-281 -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64 -mno-check-zero-division
evidence: verified
date: 2026-12-09
---

What the function (or case) looked like and the exact compiler and flags:

A 1387-instruction N64 effect handler in an overlay linked without its KSEG0 bit (SN64 GCC 2.8.1, the function's
flags plus the per-function `-mno-check-zero-division` this match added). A `switch` on a state word: case 1 sets up
tables (a sine table loop, ten particle records, a 13-entry ramp); case 2 animates three sections, each fetching a
vertex buffer from the same allocator (`func(8)` in section one, `func(0xC)` in section two) and a particle loop that
colours four vertices through a pointer to a colour global and passes the global's first byte to a draw call. Fifteen
raw literal-pool reads (`lui $at, 0x21; lwc1 $fN, 0x58xx($at)`); the pool's values come from the ROM (the overlay's
pool sits at ROM `0x215814 + 0x1BEFBE0` here, found from another function's known pool sequence in the same overlay).

The source change, and the measured result before and after (scores, the judge used):

Local fast judge with `-mno-check-zero-division` added unless said (app: the running app's judge).

| step | edit | score |
|---|---|---|
| 0 | an earlier agent's best (app 1610 under the function's own flags) | 570 |
| 1 | the loop counter `i = 0` sunk past the call to just before its loop (`statement_sink_past_call`) | 365 (app 1405) |
| 2 | the vertex pointer's `p = (char *)p + 0x40` and the particle loop's `p++` moved into the `for` headers after the counter step (`loop_tail_step_into_for`) | 330 |
| 3 | the colour pointer `col = (char *)&SYM;` set as the particle loop's first statement (`symbol_pointer_into_loop`) | 475 raw, 325 with the 64.0 load first in the preheader (app 1225) |
| 4 | the raw `*(f32 *)0x2158xx` reads written as literals (`-32.0f`, `0.5f`, `16.0f`, `360.0f`, `0.125f`, `64.0f`...) | 4920 (the local judge charges literal pool reads it cannot place) |
| 5 | `0.125f` and `64.0f` written at their uses instead of in locals (`block_float_literal_inline`, `preheader_local_inline`) | 4670: only the section-two buffer's register swap left |
| 6 | the section-two buffer written as the section-one buffer's local (one `s16 *` for both allocator results, `parallel_block_local_merge`) | 0 |

The app's `compiler_experiments` trial with `-mno-check-zero-division` was EXACT; `suggest(trial_id=...)` refused
("needs a local ROM project with frozen compiler diagnostic inputs"), and `suggest` with the compiler, flags and source
given explicitly saved the match (app: matched, 0).

Why the steps work:
- About 900 of the first 1610 was one `4 / life`: the target has a bare `div` with no `bnez; break 7`.
- Literals, not raw reads, are what let loop.c treat the pool values as constants: the 360.0 wrap compare's
  register pair (f1/f3) and the 64.0 load's place after the hoisted colour pointer both came right only with literals.
  A raw `*(f32 *)K` read is ordinary memory a call may clobber, so loop.c never hoists it.
- The colour pointer set inside the loop lets cse share one `%hi(SYM)` with the body's read of `SYM`; loop.c hoists
  both and the `%hi` stays in `$s3` (`lbu $v0, %lo(SYM)($s3)`).
- Section two's buffer pointer (18 refs over 245 insns, priority 0.29) lost `$s0` to the loop's address induction value
  (89 refs, 2.29). Merged with section one's buffer (180 refs), it is allocated first and takes `$s0` as in the target.

Failed experiments that would otherwise be repeated:

- Splitting the buffer's step (`p += 0x20; p += 0x20`), stepping it as `(Vtx16 *)p + 4`, or reusing other locals for
  it (`var_s0`, `temp_s3`, the matrix pointers): no change or worse; only the other allocator result's local worked.
- Colour stores through the global (`(&SYM)[15] = ..`): 1490; all four colour reads through the global: 745.
- Raw-read orderings of the 0x215828 (360.0) local, compare operand order: no change (fixed by literals).
- Setting the 64.0 local inside the loop with raw reads: never hoisted (a memory read across a call).

What is controlled evidence and what is one function:

One function. Each step's family reproduces it byte for byte from its pre-state (decomp-repair #2841, #2843, #2845,
and `statement_sink_past_call`, `preheader_local_inline` already there). The pool values were read from the ROM, and the
mechanisms are read from this function's cse/loop/greg dumps.
