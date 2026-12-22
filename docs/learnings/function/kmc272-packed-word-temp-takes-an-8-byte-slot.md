---
title: kmc272 packed word temp takes an 8 byte slot
kind: function
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

An N64 racing game's vertex-block setup (105 instructions, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`, the function's
own profile). It copies an unaligned word from data into the frame (`lwl/lwr`, `swl/swr` to `0x18($sp)`, `lw` back and
`sw` to `0x20($sp)`), passes `&id` (`0x1c`) and `&flags` (`0x20`) to calls, then fills 25 blocks of three vertices from a
triangle table (`s32 [25][3]`) and a 2D point table in two nested counted loops.

The source change, and the measured result before and after (scores, the judge used):

Saved best 4056 (app judge; `fast_judge.py` gave the same). A rewrite from the target scored 14, then 4, then 0:
- Inner counters set in a `for` after the call (not before it, where they lived across the call in `$s` registers),
  the tables read as declared arrays, `D[T[i][2 - j]].x` (the target's `lui $at; addu $at,$at,$v0; lwc1 %lo(D)($at)`),
  not char sums from hoisted bases: 4056 -> 14.
- The block written as a record member, `((Blk *) ptrs[i])->v[j].s` (`addu` with the base first): 14 -> 4.
- The packed temp `U4 t; t = *(U4 *) D; flags = t.v;` (U4 a packed one-word struct) as a word local filled through the
  cast, `s32 t; *(U4 *) &t = *(U4 *) D; flags = t;`: 4 -> 0 (the only rows left were stack offsets, every later local
  4 bytes high). `__builtin_memcpy(&t, D, 4); flags = t;` is also 0.

Why: a BLKmode local (the packed struct) is given its slot by stmt.c `expand_decl` -> `assign_stack_temp(mode, size, 1)`,
which allocates with `assign_stack_local(BLKmode, size, -1)`; align -1 rounds the size up to BIGGEST_ALIGNMENT (8 bytes).
A word local whose address is taken gets its slot later from `put_reg_into_stack` -> `assign_stack_local(SImode, 4, 0)`:
4 bytes, in the order the addresses are first taken. Read in the installed gcc-2.7.2-kmc-source (function.c, stmt.c).

Library: the edit is decomp-repair rule `packed_word_local_through_cast` (#4486): 4 -> 0 here, 4056 -> 3774 on the
saved best, 124 -> 120 on the library's own chain. m2c's draft (`t = M2C_UNALIGNED32(D)`) already reaches the word form
through `unaligned_word_copy`. The chain from the saved best stalls at 120 on the triangle table's row pointer (m2c's
`p = T; ... *(s32 *)(p + (2 - j) * 4); p += 0xC;`): it needs `extern s32 T[][3]` read `T[i][2 - j]` with the duplicate
counter merged (120 -> 60, then the library's `assignment_at_use` 0); repair request 1797959068-303d.

Failed experiments that would otherwise be repeated:

- Any order of the three declarations (packed temp, `id`, `flags`): 4 every time; the slot size, not the order, is wrong.
- Other BLKmode temps: `struct { char c[4]; }`, a packed union: 4. `packed, aligned(4)`: 3708 (aligned `lw`);
  `packed, aligned(2)`: 509. `U4 flags` passed directly: 383. `flags = ((U4 *) D)->v;`: 3848 (no frame copy).
- Table read through a cast instead of the declaration, `((s32 (*)[3]) T)[i][2 - j]`: 871 in the exact source.
- `(s16) (s32)` casts on the stores: 45; staged `s16` temporaries before the stores: 60.

What is controlled evidence and what is one function:

One function; each score is the app's judge on one source. The slot rule is read from the compiler source and matches
every variant measured.
