---
title: a dead reload of y and a second copy of x are an inline pair setter
kind: function
compiler: sn-n64-272-0006 -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

About a dozen functions of an N64 puzzle game step an object's x, copy x and y to two halfwords in the frame, reflect x
off two limits (its step negated) and store both back. The target:

```
lhu $v0,0x28($s0); lhu $v1,0x40($s0); lhu $a0,0x2A($s0)   # y is loaded and dropped
addu $v0,$v0,$v1; sh $v0,0x28($s0); addu $a0,$v0,$zero     # x copied to a second register
lhu $v0,0x2A($s0); sh $a0,0x10($sp); sh $v0,0x12($sp)
...
nor $v1,$zero,$v1; addiu $v1,$v1,1                         # the step: ~v + 1, not negu
...
lhu $v0,0x10($sp); lhu $v1,0x12($sp); sh $v0,0x28($s0); sh $v1,0x2A($s0)
```

The source change, and the measured result before and after (scores, the judge used):

```c
static inline void set(Pair *v, s16 x, s16 y) { v->x = x; v->y = y; }
static inline s16 negated(s16 v) { return ~v + 1; }

set(&p->pos, p->pos.x + p->dx, p->pos.y + 0);
set(&t, p->pos.x, p->pos.y);
if (t.x < LO) { s16 d = p->dx; t.x = 2 * LO - t.x; p->dx = negated(d); ... }
set(&p->pos, t.x, t.y);
```

`fast_judge.py`, from the machine draft: 2071 -> 0 (two functions of 49 instructions), 1101 -> 0 (37 instructions). The
rule `frame_pair_inline_setter` (decomp-repair) writes it from the draft: those three to 0, and 3442 -> 690, 4602 -> 1415
and 3912 -> 1909 on larger functions with the same block in them.

Failed experiments that would otherwise be repeated:

- The pair copied as a struct (`t = p->pos;`): `lwl`/`lwr` and `swl`/`swr` (1700 to 3050).
- Plain member stores in every order, with halfword or word locals for the values, `u16` or `s16` fields, and the
  assignments in `do { } while (0)`: about 300 combinations, none below 185. The best had `y += 0` first, a local for the
  step and locals for the final loads; the x copy never got its own register.
- `-step` for the negate: `subu`/`negu`, not `nor; addiu`.
- The inline's step passed as the field itself (`p->dx = negated(p->dx)`) with no local, and y passed without `+ 0`: 500.

What is controlled evidence and what is one function:

The three matches and the rule's children are exact-judge results. That the setter's argument registers are what keep the
x copy apart is a hypothesis: the dumps were not read.
