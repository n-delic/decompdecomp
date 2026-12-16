---
title: IDO 5.3 float fade update: compound, commuted product and literal-right compare only together
kind: function
compiler: ido-5.3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-16
---

What the function (or case) looked like and the exact compiler and flags:

A 167-instruction N64 display-list fader (IDO 5.3, `-O1 -mips1 -G 0`): eight `gfx++` commands, then a call
returning an elapsed count and a float global stepped down by that count times a rate, the function returning
whether the fade reached zero. Two matched siblings beside it have the same body. The saved best (20) wrote the tail as

```c
if (0.0 >= (f64)(D_fade = D_fade - ((f32)n * D_rate))) {
```

and the only differing rows were four float registers around the `mtc1`/`cvt.s.w`/`lwc1`/`mul.s` (the target's
`mul.s $f16, $f6, $f10` has the rate load first and the conversion second).

The source change, and the measured result before and after (scores, the judge used):

`if ((f64)(D_fade -= D_rate * (f32)n) <= 0.0) {` (or the update on its own line and `if ((f64)D_fade <= 0.0)`,
the matched sibling's spelling): 20 -> 0, confirmed by the app's `compile_and_diff`. Three edits, measured with
`fast_judge.py` from the saved best, every subset:

| compound `-=` | factors exchanged | literal on the right | score |
|---|---|---|---|
| | | | 20 |
| yes | | | 20 |
| | yes | | 20 |
| | | yes | 40 |
| yes | yes | | 20 |
| yes | | yes | 40 |
| | yes | yes | 40 |
| yes | yes | yes | 0 |

Moving the assignment out of the condition onto its own line gave the same results for every subset measured (seven
of the eight). The implicit conversion (`D_rate * n`) and the explicit cast (`D_rate * (f32)n`) compile the same.

Failed experiments that would otherwise be repeated:

`prove_chain.py --families all` judged 400 of 902 children with no improvement: no family offered the three edits
together, and none of the 219 library proposals from the saved best mirrored the literal-first compare or exchanged
the product's factors (`float_compare_sides_swap` needs both sides parenthesised; `float_compare_operand_flip` needs
a negated compare). Every single and paired step is neutral or worse, so a one-step chain cannot reach it.
decomp-repair `float_update_compare_mirror` now offers the whole set first and every subset after it.

What is controlled evidence and what is one function:

One function (verified by the app's judge), with the subset table above measured in the isolated judge. Why IDO
5.3's float registers follow all three written orders is a hypothesis (the expression tree's operand order decides
the order the front end makes its temporaries); IDO's source is not available to check it.
