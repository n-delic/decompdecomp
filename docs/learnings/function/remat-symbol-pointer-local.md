---
title: remat symbol pointer local
kind: function
compiler: SN GCC 2.7.2 (sn-n64-272-0001) -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-13
---

What the function (or case) looked like and the exact compiler and flags:

A 4518-instruction primitive-list renderer of an N64 game (frame 0x110), SN GCC 2.7.2 with
`-G0 -mips3 -O2 -mgas -meb -mhard-float`: a `while (prim[3])` walk over PS1-style triangle (0x34) and quad
(0x3C) records with five colour modes (plain, scaled, environment map, environment map scaled, lit), each path
ending in the bucket and vertex-record emit of the matched quad emitter beside it. Far more values than registers:
`$t2` and `$t7` are reload's registers in the whole function, colours, alphas and most of the walk's state live
in stack slots, and every slot follows declaration order.

The target indexes two global tables, a per-vertex flag byte table and an 8-byte light record table, by forming
the whole address in a reload register each time: `lui $t2, %hi(T); addiu $t2, $t2, %lo(T); addu $v0, $t2, $v0`
(and for the light record's second and third halfwords, the address `T+2`/`T+4` as its own symbol, which splat
names `T+2`, then `addu`).

The source change, and the measured result before and after (scores, the judge used):

Measured with the app's judge (`fast_judge`, then `setup.py try`):

- Tables written by name (`D_flags[i]`, `D_lit[i].r`): 105158. cc1 gives its own form, `lui $at, %hi(T);
  addu $at, $at, $i; lbu $v0, %lo(T)($at)`, one instruction short at each access.
- `u8 *flags = D_flags;` set once before the walk and `flags[i]` at each use: 90198. The local has a REG_EQUIV
  note (set once, to a constant address); global.c leaves it on the stack and reload rematerialises the address
  into its reload register at each use, which is the target's `la` + `addu`.
- The light table the same way, `Lit *lit = D_lit;`: 89120. Now the decomp-repair family
  `remat_symbol_pointer` (decomp-repair #3163): run on the macro-expanded 105158 candidate with the target's rows
  it offered both tables and the all-tables child judged 89120.
- Later in the same function (not part of the family): vertex-record colour packing written
  `(g) + (r) * 256` and `(b) * 256 + (a)` instead of `(g) + ((r) << 8)`, `((b) << 8) + (a)`: 88096 -> 72132,
  the target's `sll 16; sra 8` of each signed halfword colour (a sibling session's `shifted_term_multiply`
  family). Then `dist = ((z - pz + 0x1068) << 1) / 4 + 0x200` and `if (k0 <= 0)` in the environment-map
  clamp: 64417.

Failed experiments that would otherwise be repeated:

- Three per-channel pointers `s16 *lr = &D_lit[0].r, *lg = &D_lit[0].g, *lb = ...` indexed `lg[i * 4]`: these
  give the target's `T+2`/`T+4` symbols in the lighting code exactly, but the extra locals moved the allocation
  elsewhere: 75850 against 72132 with one `Lit *` (and 68135 against 64417 later). The `T+2` form is reload
  rebuilding `lit + 2` as one constant, so the original probably had one pointer and a spelling that adds the
  field offset before the index; `(&lit->g)[i * 4]` compiles the same as `lit[i].g`.
- `*(D_flags + i)` and a cast pointer macro for the table: no change (105158), the array spelling is what matters.
- Separate u/v locals for the quad case: 223759 (much worse); the target shares them between the triangle and
  quad cases.

What is controlled evidence and what is one function:

One function. The REG_EQUIV/rematerialisation mechanism is GCC 2.x reload's general behaviour for a spilled
pseudo equivalent to a constant, so the family is offered only where the target shows the rebuilt address at
least twice in a register other than `$at` and the saved registers. The remaining difference at 64417 is register
allocation: in the target the triangle's first two colours and a giv of the index pointer are spilled while the
third vertex's `u` sits in `$s1`, which needs the colours below the texture coordinates in global.c's priority;
not reproduced yet.
