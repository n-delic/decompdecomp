---
title: IDO 7.1 two guarded child virtual calls: the vtable pointer is $v1 in the target and $v0 in every C and C++ spelling (6 register rows, score 30)
kind: experiment
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: observation
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

An N64 object's "set inactive" method (`func_802E756C`, 62 instructions, Aero Fighters Assault; `ido-7.1 -O2 ...`): it
calls a flag setter, frees a dobj id when it is not 0xFFFF, calls one virtual method (`vt+0x54`, `0.0f`) on each of
two embedded sub-objects (vptr at `arg0+0x368` and `arg0+0x458`), then for each of two child pointers (`arg0+0x770`,
`arg0+0x774`), `if (c != NULL) { c->h = 0 (sh 0x1b4); vcall(vt+0x7C)(c + 0x50 + *(s16 *)(vt+0x78), c); }`.
Every instruction and every other register of the m2c draft is the target's; only the child blocks differ: the
target loads the child's vtable pointer into `$v1` (`lw $v1,0x100($a1); sh; lh $t1,0x78($v1); lw $t9,0x7c($v1)`, twice)
and every spelling here puts it in `$v0`. Six register rows, score 30. The two sub-object calls ahead of them are
`$v0` in the target and in ours. Same result under ido-5.3 (30) and ido-7.1 -O3 (30).

The source change, and the measured result before and after (scores, the judge used):

Solved later (30 -> 0): an empty `if (r) {}` on the second sub-object call's result in each guarded block, with the
first sub-object call typed void; see `finding/ido-empty-if-on-call-result-makes-v0-busy.md`.

No match. How to read why, which is what was learned: the ido-7.1-listing build prints, per live range, the registers
uopt may not use (`forbidden: [..]`, from fixed-register uses in the range's blocks: `$a0`/`$a1` call arguments, `$v0`
a call result consumed or the return value live through the block) and the ranges it interferes with
(`-Wo,-zdbug:5 -Wo,-l,regs.L` through `cc`, the same as `compiler_passes`' table). Ours: the vtable ranges of both
child blocks are `forbidden [3 4]`, no interference with a `$v0` range, so first-fit gives `$v0`. For the target's
`$v1`, those two blocks (and not the two sub-object blocks) need `$v0` forbidden or an interfering `$v0` range, with
no instruction emitted for it. Making a call result consumed (stored to a global, `return call()`, `r = call()` for
any subset of the four calls, with `return r`) forbids `$v0` only on the ranges in the blocks BEFORE the consumer
(the sub-object block and the child pointer), never in the consumer's own block, so it cannot give this pattern.

Failed experiments that would otherwise be repeated (all 30 unless noted, judged with fast_judge):

* One shared local for all four vtable pointers, separate per pair, per block, 187 partitions (up to four shared variables) of
  {c1, c2, v1, v2, p1, p2} into shared variables.
* Declaration order: all 5040 permutations of the seven locals. Types of the vtable locals (void *, s32, u32, u8 *,
  s32 *, s16 *, char *, u16 *, s8 *, u32 *, void **), shared or not, `sh` before or after the load, the child
  pointers as u8 */void */s32 *: 792 variants.
* The vtable pointer inline (no local), in either or both child blocks; the child pointer inline; block-scoped locals
  (`void **v` as in the matched `freeObjDobjs`); each `register`; the flag store before or after the load.
* Callee return type void/s32/u8/f32/f64/void */s16/long long/u32, with the result discarded, assigned to a local or a
  global; function return type s32 with `return` on any one call, on both, or `r = call; ... return r` for every
  subset of the four calls (frames and scores 245-2520).
* A `for (i = 0; i < 2; i++)` over the two child pointers (not unrolled, 2916), with an index, a stepped pointer or a
  do/while.
* Random combinations (3000) of: argument sum order (4 spellings), `c != NULL`/`!= 0`/`if (c)`, store-before-load,
  shared/separate locals, local types.
* C++ under `ido-7.1-ncc` (the same engine the project's other virtual-call functions use): the sub-objects as
  `struct E { u8 pad[0xB0]; virtual ...; }` (vptr at 0xB0, entry n at +8n, so vt+0x50 is the 10th virtual) and the
  child as `struct Child : Pre(0x50), Kid(0xB0 data, vptr) { ... s16 flag at 0x1b4 }` called as `c->v14(c)`: every
  instruction matches at 30 as well, again `$v0`. With `Child *c` as a parameter type, `void *`, `Pre *`, an inline
  `stop()` that stores the flag and calls, members of a typed owner (`Child *kid[2]` or two members), the emitter
  call through a member, a pointer or a cast: 30 each. A `Kid *k = c;` conversion before the call adds `move $v0,$a1;
  beqz` and `addiu $v0,$a1,0x50` (2655): not it.

What is controlled evidence and what is one function:

One function, no match; the sweeps are controlled (one compiler, flags fixed). The same unexplained `$v0`/`$v1` choice
is in `ido-loop-vtable-pointer-v1.md` (twins at 20): in both the original keeps `$v0` busy over a child call's vtable
load without emitting code. Untried: a construct from the real translation unit that makes uopt see a `$v0` value
through those blocks (the sub-object calls' results are `$v0` values the original may read somewhere), and a build
whose frame or neighbours decide uopt's colouring order.
