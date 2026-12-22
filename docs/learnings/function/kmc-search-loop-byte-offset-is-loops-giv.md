---
title: a byte offset stepped beside a search loop's counter is loop.c's own giv; write the indexed for over a typed row table (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

An N64 racing game's display-slot allocator, 61 instructions, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2` (the
project's profile, unchanged). It searches a table of 0x58-byte rows for the first whose first halfword is 0, up to a
count global, gives up past 200, raises the count and the high-water global, fills two fields and calls a setup routine.
The target loads the count once (`lw $a1; blez $a1`), sets the offset to 0 *after* the entry branch (`move $v1, $zero`
in the fall-through), and reads each row as `lui $v0, %hi(T); addu $v0, $v0, $v1; lh $v0, %lo(T)($v0)` with `$v1 += 0x58`.

The saved best (125, seven agents, 36 attempts) was m2c's loop with a byte offset `j` stepped beside the counter, a
`while (1)` with the bound test `goto done` into a `do { done: if (i >= 200) return NULL; } while (0);` in the `else`
arm, a `(unsigned char)` cast on the bound (an extra `andi`) and a `volatile u64` frame pad.

The source change, and the measured result before and after (scores, the judge used):

All scores are the app's judge (`fast_judge.py`, confirmed by `compile_and_diff`).
1. The loop as the indexed `for` it came from, no offset variable, no cast, no pad:
   `for (i = 0; i < N; i++) { if (*((s16 *) (T + i * 0x58)) == 0) break; } if (i >= 0xC8) return NULL;`: 465.
   The structure, frame and the post-branch `move $v1, $zero` now agree (that move is the reduced giv's start, which
   loop.c puts in the preheader after the copied entry test); only the giv differs: it took the symbol in
   (`lui; addiu %lo` hoisted, `lh 0($v1)`).
2. The table declared as typed rows, read as an element: `extern Ent T[];` (a 0x58-byte record whose first member is the
   `s16`), `T[i].x == 0`, `p = &T[i];`: **0**. `extern s16 T[][0x58 / sizeof(s16)]` with `T[i][0]` is 0 too, as is
   step 1 with the product factored, `T + ((i * 11) << 3)` (decomp-repair `const_mul_shift_factor`).

Keeping `j` with the indexed loop (`for (i = 0, j = 0; ...; i++, j += 0x58)`) was 285: `j = 0` lands before the entry
branch and `i`/`j` swap registers. A guarded `do { } while (i < N)` was 1177: the frame shrinks by 8 (0x28 -> 0x20) and
jump threading peels the first test. The `for`'s copied entry test keeps the target's 8 frame bytes.

Failed experiments that would otherwise be repeated:

At step 1 every *cast* spelling of the row read stays at 465: `((s16 (*)[0x58 / sizeof(s16)]) T)[i][0]`,
`((struct { s16 v; char pad[0x56]; } *) T)[i].v`, `((s16 *) T)[i * 0x2C]`, `*(s16 *) &((struct { char b[0x58]; } *) T)[i]`,
`extern struct { char b[0x58]; } T[]` read as `*(s16 *) T[i].b`, `extern char T[][0x58]` read as `*(s16 *) T[i]`,
`(u32) i * 0x58`, `0x58 * i`, `&T[0] + i * 0x58`, `T + (i * 0x58)` for `p`. `(s16) i * 0x58`: 1300. Only a declared
array whose element read has the loaded type (an ARRAY_REF/COMPONENT_REF of `s16`), or the factored product, keeps the
symbol out of the giv. The later `p = T + i * 0x58` line does not matter (record type with a byte-arithmetic `p`: 0).

What is controlled evidence and what is one function:

One function, but each claim above is a controlled single-edit comparison from the same base. Library: decomp-repair rule
`offset_search_loop_index_for` (#4076) makes step 1 from the saved best or from m2c's `goto loop` form (125 -> 472 with the
best's pad, then `const_mul_shift_factor` 7 and `scaffold_strip` 0; `prove_chain.py --combine 8` finds that chain by its
lookahead once the rule is loaded). The typed-row finish, which no rule can write in the same child (it retypes the
extern from the body's captured type and stride and re-casts other uses), is repair request 1797902344-8aa2
(`table_record_subscripts` gives no child on this read form).
