---
title: The DF mult unit spaces products 8 insns apart and source order picks their slots
kind: finding
compiler: SN GCC 2.7.2 (sn-n64-272-0001) -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-13
---

What the function (or case) looked like and the exact compiler and flags:

A 257-instruction N64 ring-strip renderer (frame 0x60), SN GCC 2.7.2 (`sn-n64-272-0001`) with
`-G0 -mips3 -O2 -mgas -meb -mhard-float`. A `do { } while (angle < 6.28318)` loop calls sin and cos, keeps the
previous pair, and when `angle != 0.0` writes three display-list commands and six vertices. Each vertex's x and y
are `(s32)(trig * radius)` for radii 150/140, 80/60 and 220 in doubles (12 `mul.d`, 12 `trunc.w.d`). The vertex
writes go through the global vertex pointer. The first x is written `*(s16 *)D_vtx = t`, which makes the
compiler reload the pointer after it; the other fields are struct stores.

How the target's registers were read back into a source model:

- The trunc scratch tells which pseudos local-alloc saw. The target's first three truncs use `$f16` as scratch
  while `$f0`-`$f14` hold four converted floats and four products. Later truncs take whatever register a product
  just freed. That is local-alloc's "lowest free over the scratch's one-insn life, allocated last". So the twelve
  products are single-set block-local temporaries, not four reused variables. Reused variables are global
  pseudos, and local-alloc doesn't count them as busy.
- Pool order plus GPR constants identify literals. 140.0 and 80.0 sit in `$s6/$s7` and `$s4/$s5`
  (`lui`/`ori`, `mtc1` into the reload register). 60 and 220 are in `$f30`/`$f24`. The pool holds 150.0
  twice, which is reload rematerialising a spilled constant pseudo once per use. So all radii are literals. The
  callee-saved FP registers are exhausted, so the loop's constants fall back to GPR pairs or memory.
- `pc = c` written above the cosine call is scheduled below the angle's `cvt.d.s`, so `pc` reuses the angle's
  register (`$f20`). The angle survives the body only as the double kept for the `+= 0.314159` step.

What sched1 does with the products (read in `sched.c` and the `-dS` trace):

- The R4000 "mult" unit for DF multiplies has simultaneity 1 and an 8-cycle delay. In the first scheduler a
  `mul.d` blocks every other one for about 8 cycles, so the products come out about 8 insns apart whatever their
  source position.
- A product becomes ready when its trunc is scheduled (backwards). It is boosted as a birthing insn. When the
  unit frees, it competes with the other ready products. Ties break on dependence class, then on LUID: the
  later source statement takes the later slot. Source order of independent product statements therefore
  decides which product takes which slot. That ordering sets local-alloc's lifetimes and the FP registers.
- A shared `s32 t` for every conversion chains the truncs (anti-dependences) in source order. The first x store
  through a cast is not a struct store, so every later vertex store depends on it. All stores then get
  priority 8-10 and keep source order.

Measured with the app's judge (`fast_judge`, then `setup.py try`):

- Clean literal source with products as single-set locals computed before the vertices, in vertex order:
  11937. Product statements reordered (`x0 y0 x2 x5 x1 y1 x4 y2 y3 x3 y4 y5`), nothing else changed: 8091.
  The library's `assignment_run_move` offers these one move at a time.
- Saved best 4940 (extern doubles for the two in-body 150.0 loads), with `one_web_split` giving the last vertex's
  y conversion its own `s32`: 4810.
- Then `store_pair_move` (the last y store below its vertex's colour stores): 4805, the saved best. A full
  `prove_chain` of every family (3000+ children, merges and lookahead) finds nothing further.
- From the four-variable literal source (6885), a 16-step library chain reaches 5310:
  `first_member_plain_store`, `pure_temp_inline`, `identical_statement_comove`, `run_weight_scope` and store
  moves. From the single-set literal source (8091) it reaches 7346. Neither beats the extern-constant 4805.
- `global_value_address` and `expression_or_near_repair` offered `field = 0x8008A6FC` for `field = D_global`
  while the target loads the global (`lw`). The child scored better through allocation changes, but it is not
  the same program: exclude those families when chaining on a function that reads that global.

Failed experiments that would otherwise be repeated:

- `do { } while (0)` around each command, each vertex, the vertices or the whole body: every variant worse
  (6130-11660 from 4940). Loop notes are full scheduling barriers, and the target interleaves products with
  the command stores and the vertices' stores.
- Four reused f64 product variables (x1/y1/x2/y2 set twice each): their pairing matches the target's register
  reuse, but they are global pseudos. Local-alloc then puts the trunc scratch in `$f8`, and the angle double
  takes `$f12` (6885 best).
- f64 copies of the four floats (`dps = ps`) with `dps *= 220.0`: worse (9225-11250). Single-set copies
  propagate away.
- `-mcpu=r4300` is rejected by this cc1; `r4600`/`r4650` are worse.

What is controlled evidence and what is one function:

One function. The mult-unit spacing and LUID tie-break are general GCC 2.7.2 sched1 behaviour for MIPS R4000
(`mips.md` "mult" unit, `rank_for_schedule`). Still open: the target has the double angle in `$f18`. That needs
sched1 to keep eight body values in `$f0`-`$f14` with `$f16` as scratch. The target's product slot order
(x0 y0 x1 y1 x2 y2 x5 y5 x3 x4 y3 y4) gives `y5` an earlier slot than its last trunc allows under the model
above, so sched2 or a source shape not yet found moves it.
