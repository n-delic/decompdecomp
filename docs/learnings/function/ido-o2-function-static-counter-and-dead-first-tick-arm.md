---
title: IDO -O2: a function-scope static counter, and a never-taken arm that orders the saved registers
kind: function
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

libultra's VI manager thread (99 instructions) in an N64 puzzle game: a `while (1)` message loop with a two-case
`switch`, a halfword counter and the 64-bit clock update. `beql` in the target says `-mips2`; the project's default
profile scored 5037. Two symptoms no spelling of the loop moved:

- every store of the counter is `lui $at, %hi(G); sh $v1, %lo(G)($at)`, while three other globals used in the same loop
  have their addresses in `$s1`..`$s3`. Ours put the counter's address in a saved register too, and saved `$fp`;
- then only those three addresses were in the wrong saved registers (the 64-bit clock in `$s3`, not `$s1`).

The source change, and the measured result before and after (scores, the judge used):

`fast_judge.py`, from the closest saved draft, one decomp-repair rule a step (decomp-repair #4356):

| step | score |
|---|---|
| draft under this profile | 2070 |
| the counter declared `static u16 G;` inside the function (`extern_scalar_function_static`) | 774 |
| the clock update as the SDK writes it, with its `if (first) { count = osGetCount(); T = count; first = 0; }` arm (`clock_accumulate_dead_first_read`) | 149 |
| the counter stepped and tested itself, `G--; if (G == 0)` (`global_masked_step_tested`) | 10 |
| the message pointer declared third, the `switch` selector's local dropped (`passed_local_third_frame_word`) | 0 |

`first` is set to 0 before the loop and to nothing else, so the arm never runs and leaves no instruction. It is in the
original library source; it is not padding. On otherwise exact C: without the arm 100, with a file-scope counter 2146.

Failed experiments that would otherwise be repeated:

- The counter as a file-scope `static`, or defined in the file without `extern`: 2151, the same as `extern`.
- Without the arm, every order of the three globals' declarations, `s32` or `u32` types, about twenty spellings of the
  clock update, and the byte-identical preceding function put in front: 100 or worse.
- `first = 0` written in a block right beside the `if` instead of before the loop: 100, as if the arm were not there.
- `T += count` for `T = T + count`: 505.
- Putting unrelated functions in front looks like it changes the registers (200 to 500) but only moves the epilogue's
  alignment nops: compare the `lui $sN` rows, not the score.

What is controlled evidence and what is one function:

One function; the scores above are controlled, one edit at a time. Hypotheses (IDO has no source): uopt treats a
function-scope static as a register candidate and an extern as an address worth hoisting; it counts the uses of a global
before it deletes an arm whose test is a known 0, so the arm's store still raises the clock's priority.

A reusable reading: when the hoisted globals of a loop are right but sit in the wrong `$sN`, and the one that should come
first has no more visible uses than the others, look for a deleted arm that used it, above all in library code.
