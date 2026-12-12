---
title: float store conversions share one int local
kind: finding
compiler: sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: controlled
date: 2026-12-12
families: float_store_temp_chain
---

What the function (or case) looked like and the exact compiler and flags:

A 257-instruction N64 vertex-ring builder (SN64 GCC 2.7.2 0001, `-G0 -mips3 -O2 -mgas -meb -mhard-float`): a loop over an
angle calls sin and cos, and on every step but the first writes three display-list commands and six `Vtx` records whose
x and y are double products of the previous and current sin/cos (`ps * K`, `pc * 140.0`, ...) stored into `s16` fields.
The target converts each product right before its store, always through `$v0`: `trunc.w.d $fN, $fM; mfc1 $v0, $fN;
sh $v0, off($v1)`, twelve times, and its double temporaries fit in `$f0`-`$f16`, leaving `$f18` for the angle as a double.

The source change, and the measured result before and after (scores, the judge used):

Written plainly (`v->x = ps * K;` for each field) the first scheduler hoists every `fix_truncdfsi2` and its `mul.d` to the
top of the block: a conversion has no memory dependence, and `sched.c`'s priority is the longest path *from* the block
start, so the low-priority conversions are scheduled last in its backward pass, i.e. placed first. Twelve converted values
then sit in twelve integer registers, the products overflow the caller-saved FPRs, the angle's double goes to a
callee-saved one and a trig value is pushed into a GPR (`mfc1 $s3, $f0`, frame 0x70 instead of 0x60).

Routing every converted value through one function-level integer local (`s32 t; ... t = ps * K; v->x = t; t = pc * 140.0;
v->y = t; ...`) gives each conversion an output dependence on the previous one and an anti dependence on the previous
store, so the scheduler keeps conversion, `mfc1` and store together in source order, as the target has them. Measured with
the app's judge (`fast_judge.py`) on a clean typed rewrite: 14744 -> 10064 from this change alone; the decomp-repair family
`float_store_temp_chain` produces exactly that child (both its `s32` and `s16` children score 10064). Further faithful edits
on top (double products through reused `f64` locals, so a product's set also waits for the previous use) reached 5450.

Failed experiments that would otherwise be repeated:

- `-fno-schedule-insns` (as an added flag) on the plain source: 10285-12810, worse; the target was scheduled.
- Applied to the old m2c-shaped best (`M2C_FIELD(p, s16 *, k) = (s16) (s32) (x * K)` with every product already in its
  own `f64` temporary): 7167 -> 7167 (`s32`) and 11302 (`s16`); the products there were already split, the chain helps
  only where the conversions are what the scheduler hoists.
- All twelve products in twelve distinct `f64` locals computed before the stores: 10854-11154 (the products hoist instead).

What is controlled evidence and what is one function:

Controlled: the same source with and without the shared local, judged by the app's judge, differs only in that the
conversions stay in order (one function). The `sched.c` reading (priority is the longest path from the block start;
`rank_for_schedule`) is from the SN64 GCC 2.7.2 source; that a shared destination serialises the conversions is what the
dumps (`passes.py`, sched order) show for this function, not yet seen on a second one.
