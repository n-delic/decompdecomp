---
title: IDO -O3 copies an 8-byte pair through an even/odd temporary pair only as one s64 value
kind: function
compiler: ido-5.3 -O3 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: observation
date: 2026-12-18
---

What the function (or case) looked like and the exact compiler and flags:

A 63-instruction list walker in an N64 puzzle game (`ido-5.3 -O3 -mips2 -G 0 -non_shared -Xcpluscomm
-Wab,-r4300_mul`, the function's own profile). For each object in a linked list whose current record (an array of
0x18-byte records indexed by a byte) is in state 3, it copies two 8-byte values (offsets 0x10 and 0x18 of the record)
into the same slots of a record in a second array, clears the state, sets the other record's state and calls two
functions. The target loads each pair into an even/odd temporary pair, both loads before both stores
(`lw $t0, 0x10($v0); lw $t1, 0x14($v0); ... sw $t0, 0x48($t3); sw $t1, 0x4c($t3)`, the next pair `$t8/$t9`), and
every record address is an unnamed temporary from IDO's rotation; only the record tested in the `if` sits in `$v0`.

The source change, and the measured result before and after (scores, the judge used):

The saved best (m2c's spelling) had word locals for each half (`x = a->unk_10; y = a->unk_14; b->unk_48 = x;
b->unk_4C = y;`) and pointer locals `a`/`b` reassigned before each use: 125, register rows only (`$a1/$a2` for the
halves, `$v0/$v1` for the record pointers). Isolated judge (`fast_judge.py`, the app's judge-worker):
- each pair as one `*(s64 *)&b->unk_48 = *(s64 *)&a->unk_10;`: 140 (the halves now `$t2/$t3` and `$t8/$t9`; the
  pointers still `$v0/$v1`);
- that plus the pointer locals written at their uses (decomp-repair `m2c_value_temporaries_readback`): 0;
- written from scratch with typed records (`Elem { u16 state; s8 pad[6]; s64 p; s64 q; }`, two `Elem` arrays in the
  object, `o->b[o->idx2].p = o->a[o->idx1].p;`): 0, recorded in the app.
decomp-repair `word_pair_doubleword_copy` offers the s64 copy alone and combined with the readback, so a greedy
chain goes 125 -> 0 in one step (`prove_chain.py ... --families all` from the saved best found nothing in 400 children
before it).

Failed experiments that would otherwise be repeated:

All on the same function, same profile: a struct of two `s32` copied by assignment (IDO copies it word by word
through `$at`, interleaved, and worse), field-by-field expression copies (2390), word locals per pair in their own blocks (205),
separate locals for the second pair (200), the halves loaded before the record address (200), `register` halves
(125). Earlier agents' 40-odd spellings of the word copies all stayed at 125 or worse.

What is controlled evidence and what is one function:

One function. That IDO keeps an `s64` in an even/odd temporary pair is how its 32-bit ABI holds 64-bit values;
that no word spelling reaches the same allocation is observed here, not read in the compiler (IDO has no source).
