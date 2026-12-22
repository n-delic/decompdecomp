---
title: IDO -O1 puts the larger tree first in a load's index sum; a float distance that reloads dx while a twin caches it
kind: finding
compiler: ido-7.1 / ido-5.3 -g3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: controlled
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

1. A 1164-instruction HUD function of an N64 racing game (ido-7.1 -g3 -O1 -mips1, the rest as above), on a
   wrong -O2 -mips2 profile before. Colour chains `R[p->m*2 + p->t[p->s]].r = R[...].g = R[...].b;` in two
   branches, where `p->m` is a `u8` member and `p->t[p->s]` an `s8` member table read through another member.
   Everything matched except the `addu` of the four loaded (`.b`) subscripts: the target adds `p->m*2` first.
2. A 79-instruction distance check of the same game (ido-5.3 -g3 -O1 -mips1):
   `dx = a->x - b->x; dz = a->z - b->z; dist = sqrt(dx*dx + dz*dz) / 8.0f; ...`. The target reloads `dx` from
   its stack home for `dx*dx` while it keeps `a`, `b` and `dz` in registers. Its twin in the same file (the
   same function with `/ 16.0f`) is matched with that plain source and keeps `dx` in a register.

The source change, and the measured result before and after (scores, the judge used):

1. IDO -O1 does not keep the written order in a load's index sum: `p->t[p->s]` comes first in either written
   order, while store subscripts keep the written order. Reading the member as `(&p->m)[0]` (or
   `*(u8 *)&p->m`), a different tree with the same instructions, and writing it second puts it first:
   `R[p->t[p->s] + (&p->m)[0] * 2].b` in the four chain loads, and every store subscript back
   to the plain `p->m * 2 + p->t[p->s]`. 775 -> 0 (fast_judge, then an exact `compiler_experiments` trial and
   `suggest`; recorded as matched). With the loads plain the same source is 1435; an earlier best of 775 had
   compensated with per-site operand orders in the stores, which the fix makes unnecessary.
   decomp-repair rule `ido_chain_load_subscript_heavy_member` (RetroReversing/decomp-repair#4472).
   Small snippets: `G = D[X*2 + T[Y]].b` and `D[T[Y] + X*2].b` both add `T[Y]` first;
   `D[X + Y].b` with two plain globals keeps the written order; `D[*PT + *PU*2].b` (equal trees) adds them
   the other way round from the written order (`D[*PU*2 + *PT].b` adds `*PT` first).
2. Not solved: 235 is the best (`dz*dz + dx*dx`, dx cached). Only `dx` must stay out of the register cache.
   A label between the statements gives the target's call code but reloads `a` and `b` (350); an indirect
   store kills every cached value, `a` and `b` included. In a leaf, `s = a - GA` (a float parameter still in
   `$f12`, first operand) is never cached while `s = GA - a` is: ugen skips caching some results, but no
   non-leaf spelling of `a->x - b->x` was found that does this.

Failed experiments that would otherwise be repeated:

- Case 1: both operand orders, casts on either term or the sum (`(s32)`, `(u32)`, `(s16)`, `2u`), `<< 1`,
  `2 * m`, `(&D[p2])[o]`, `*(&D[i].b)`, `(&D[i])->b`, `((u8 *)D)[i * 44 + 0x22]`, comma or ternary forms:
  all add the table first. `(&p->m)[0]` written first (`(&p->m)[0] * 2 + t[s]`) also adds the table first.
- Case 2 (each scored with `dx*dx + dz*dz`; 355 unless noted): `f32 d[2]` (1900, addresses through `addiu`),
  a `{ f32 z; f32 x; }` struct local, unions (with `f64`, or written through one member and read through
  another), `*&dx`, `(&dx)[0]` and `*(f32 *)&dx` stores (355, 700, 700), the same on `dz` (355, 1400),
  `(&dx)[0] * (&dx)[0]` reads (600: right order, but the address in a register), initializers, `const`,
  `register` on locals or parameters, `volatile` on `a`/`b` or casts in either statement, comma forms,
  `dz` assigned inside the call (235), `dist = sum; dist = sqrt(dist)` (770), no locals at all (914),
  `dx = a->x; dx -= b->x` (555), unused bytes in the frame gap, statements joined or split across lines,
  nested blocks, empty `if`/`while`/`switch` between statements (450 and 280: labels), `volatile f32 dx`
  (170, but it loads `dx` twice). Flags: -g1/-g2 (2415), plain -O1 (455), -O2 (3967), -mips2 (915),
  `-Wo,-noalias`, `-signed`; ido-7.1 equals ido-5.3 here.

What is controlled evidence and what is one function:

Case 1 is controlled: the rule's child of the C with plain subscripts is byte-identical to the matched source
and judges 0; the matched source gets no child. Case 2 is one function, unsolved.
