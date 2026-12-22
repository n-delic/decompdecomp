---
title: cross-product loops over two vector arrays are pointer walks, and a repeated scale factor is computed before the copy (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function looked like: a 227-instruction N64 car torque accumulator. Three `for (i = 0; i < 4; i++)` loops take
the cross product of a model's wheel position (a `{ f32 x, y, z; }` array, stride 12) with a force vector of the car (three
such arrays), each loop adding the result into a torque vector. The first loop also adds `car->susp[i]` (an `f32` array)
to the position's y, and the third runs only when four state words are not all 10, skips a wheel whose `susp[i] > -0.1f`,
and scales a copied force by `(susp[i] + 0.1f) * -2.0f`. The stack vectors are `f32 t[3]`, `r[3]`, `v[3]` at `0x0`,
`0x10`, `0x20`, in that declaration order.

The tell in the target: in every loop, each vector's x is read through one register and its y and z through another at
`-4`/`0` or `0`/`4` (`addiu $a3, $v0, 0x74` and `addiu $a2, $v0, 0x7c`; `addiu $a1, $a0, 0x58` and `addiu $v1, $a0, 0x5c`),
while `susp[i]` is read as `0x620($t1)` with `$t1` stepped by 4, and the counter stays for `slti`. m2c drafts this as one
pointer stepped by 12 for x plus a fixed base indexed `i * 0xC - 4` for y and z.

Why (gcc-2.7.2-kmc-source loop.c): `combine_givs_p` combines two givs only when they are identical or when `express_from`
can write one from the other, and `express_from` needs the first giv's add to be a constant. A pointer walked beside the
counter (`p++`) is a biv: x is read through the biv itself, and y and z are address givs `p + 4`, `p + 8` with constant
adds, which `express_from` combines into the later one (the giv list is built in reverse insn order, so the last one read
absorbs the other). Indexed `base[i].y` gives givs whose add holds the base register, so nothing combines that way and cse
shares one `base + 12 * i` register with offsets for all three: the wrong shape.

The source change and the measured result (the app's judge, `fast_judge.py`; the app recorded the match):
- clean typed rewrite with `car->model->wheelPos[i].x`: 12293; with the model in a local first: 10293;
- every vector walked by a pointer, steps in the header (`i++, p++, f++`), starts before the `for`: 4296;
- the starts in the header after the counter's (`for (i = 0, p = car->model->wheelPos, f = car->force; ...)`): 2872;
- the third loop's scale computed once, before the force copy (`sc = (car->susp[i] + 0.1f) * -2.0f; v[0] = f->x; ...;
  v[0] *= sc;`): 0. Alone (indexed form) the scale is 10293 -> 7866; with the walk and starts before the `for`, 1375.

decomp-repair #4368 adds the rules `stepped_start_into_for_header` (the starts) and `vector_copy_scale_factor_local` (the
factor, as a block-local `{ f32 scale = ...; }`, also 0); from the walked form they chain to 0. The walk itself
(`element_member_walk` over two bases with the counter still read) needs Rust: repair request 1797946718-d3af.

Failed experiments: a pointer to each element taken inside the loop (`p = &m->wheelPos[i];`) 12282; flat `f32` arrays
indexed `[i * 3 + k]` 10193 (cse still shares one base); the scale local assigned just before the `*=` lines instead of
before the copy 1867; `continue` versus `if (!(susp > -0.1f)) { ... }` changes nothing. The saved best (m2c's draft, 2910)
was a dead end for `prove_chain` (2680 at the 400-variant cap).

Controlled evidence: one function, every step judged by the app's judge. The loop.c reading is from the community
reconstruction of the KMC source, matched by the measured registers.
