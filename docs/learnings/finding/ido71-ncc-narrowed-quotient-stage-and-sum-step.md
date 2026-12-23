---
title: IDO 7.1 NCC, a float chain from a double quotient needs the narrowed value in its own local and the last sum as a second statement
kind: finding
compiler: ido-7.1-ncc -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
families: [ido_narrowed_quotient_stage_and_sum_step, ido_default_filled_field_reread, ido_call_before_float_difference_pair]
date: 2026-12-23
---

What the function looked like and the exact compiler and flags:

A 178-instruction per-frame update of an N64 flight game's debris class (C++, slot of a vtable), kept at 1887 under
`ido-7.1`. It turns elapsed time into an angle through `(f64)` arithmetic (`cvt.d.s; mul.d; add.d; div.d; add.d;
cvt.s.d $fa0`), scales it (`mul.s; div.s; mul.s; mul.s $fa1; add.s $fa1, $fa1, $ft0`), calls a sine and a matrix rotation.
The target keeps `* 2.0f` as a `mul.s`, which names NCC (ido71-ncc-two-times-mul-fs0-and-continue-hoist.md).

The source change, and the measured result before and after (fast_judge.py, then the app: matched, 0):

- `d = a - p->t; x = (f32) ((f64) p->t + d / (K * d + 1.0)) * L / p->m * C * 2.0f + p->e;` with `f64 d`, 551, became
  `t = p->t + (a - p->t) / (K * (a - p->t) + 1.0); x = t * L / p->m * C * 2.0f; x += p->e;`: **18**. The stage alone is 1150, the
  step alone 1215. `cvt.s.d` into `$f12` and `mul.s`/`add.s` both writing `$f14` are the signs: coloured registers are
  locals, and two instructions in a row that write one coloured register are two statements.
- The difference is written twice: uopt shares its conversion in `$f0` by itself. An `f64` local takes two frame words, an
  `f32` one colours the `sub.s` (`$f2` for the target's rotating `$f10`).
- 18 -> 0: frame homes. Every declared scalar takes one word from the top, in registers too, so the target's homes
  (0x44, 0x3C, 0x38 in a 0x50 frame) give each spilled local's place in the list; a call's result went into the local
  computed from it.
- From the app's saved best: a call moved above two float statements it doesn't feed 1747 -> 1197, a field read again and not
  through m2c's copy 996, the stage and step 533, a field copy the saved best had lost 14, homes 0.

No scaffolding: the matched source has seven plain locals and no dead code.

Failed experiments that would otherwise be repeated:

- One angle local for the narrowed value as well: 658. A promoted `f32` difference local: 710. The narrowed value in the locals
  used later for the `+ 20.0f` sum or the first angle: 12 and 41 (homes, then registers).
- Before this, every order of the declarations and of the temporaries, dead assignments and inner blocks on the
  one-statement form: 551 at best.
- The constants as literals where the unit also has the neighbour's pool: `6.2831855f` twice is one pool word, the target has two.

What is controlled evidence and what is one function:

The stage and the step are controlled on one source (each alone, both, neither). That a coloured register names a local is
read from the output, not from uopt's source. One function.
