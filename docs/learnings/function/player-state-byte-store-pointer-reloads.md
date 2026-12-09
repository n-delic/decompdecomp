---
title: A player-state function's pointer reloads follow its byte stores
kind: function
compiler: sn-n64-281 -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: verified
date: 2026-12-09
---

What the function (or case) looked like and the exact compiler and flags:

A 565-instruction N64 player-state function (SN GCC 2.8.1, the flags above, the function's own profile; no change)
in an overlay whose float pool sits at raw addresses (`lui $at, 0x21; lwc1 $f0, 0x3f98($at)`). Nearly every
statement goes through one global state pointer (`extern State *G;`): byte, word and float fields, a 0x6C-stride
table indexed by a byte field, two float-to-u32 conversions and two calls that build vectors. The saved best (4641)
read the pool through `*(f32 *)0x213F98`, spelled the conversions out by hand and carried a `volatile` read.

The rule that decided most rows: cse keeps `G`'s load in one register across float and word stores through it, and
forgets it after a byte store (`s8`/`u8` field: the type that may alias anything). So each `lw %lo(G)` reload in the
target marks a byte store just before it in the source, and a non-byte store through the *old* register after a byte
store means the store was written after it through a copy of the pointer taken before it.

The source change, and the measured result before and after (scores, the judge used):

fast_judge (the app's judge-worker) unless said; app `setup.py try` for the recorded steps. Scores with float
literals include about 150 per pool row until the code is exact (the literal pool links only then): count rows.

- Entry: the angle read `f20 = m->unk1C;` before the `if (G->unk51 == 3)` test (the target loads it into `$f20`
  before the branch), the store order `G->unk70, unk74, unk78` then `G->unk44 = flags` (flags = `G->unk44 | 1` read
  at the top of the body).
- The restore block `G->unk28 = 0; G->unk44 &= ~1; G->unk51 = 3;` with the byte store last: the two word stores keep
  the old pointer and the `G->unk44 & 0x400000` test reloads both `G` and the word (4641 -> 4301 with the next edits).
- `G->unk2C = (u32) angle;` stored directly: GCC evaluates the left side's address before the conversion, which is
  the target's `move $a0, $a1` before `c.le.s` and the `sh` after the join (the hand-written `if (!(2^31 <= f))`
  expansion put the pointer load after the join). The same for `G->unk68 = (u32) ((f32) G->unk68 + 100.0f);`.
- Every raw `*(f32 *)0x213Fxx` read written as its literal (100, 180, 360, 25, 1.0, 0.7; the two 2^31 words are the
  conversions' own): the non-pool differing rows went 89 -> 66 at once (scheduling of pool loads differs from loads
  of memory).
- The tail's two `goto block_43;` written as their own copies (`G->unk44 &= ~1; return;` in each arm): jump2
  cross-jumps them back into one block, as the target has (66 -> 48 rows).
- Field copy blocks in the target's store order (`m->unk24, unk28, unk2C, unk1C` and `unk24, unk28, unk2C, unk0C,
  unk10, unk14`) and `G->unk70..78` before `G->unk44 &= ~1; G->unk3C = 2;` in the last block (48 -> 35 rows).
- `angle = m->unk1C; angle += 180.0f;` instead of `angle = m->unk1C + 180.0f;` (the load goes straight into the
  angle's `$f20`) and `fabs(m->unk28 - r) > D_8007AFE4` instead of `D_8007AFE4 < fabs(...)` (the global loads after
  the subtraction, the result copy in `$f1`): 4460 -> 4320 together (pool rows included).
- Last: `t = G->unk60; { State *p = G; p->unk5C = T[p->unk40].unk0D; p->unk60 = t + 25.0f; }`: the float store after
  the byte store, through the old pointer. 4320 -> 0, app verdict: byte-identical, 565 instructions. decomp-repair
  `byte_store_pointer_sink` offers this (every adjacent pair of single-line stores through one global pointer,
  swapped, inside a scope holding the pointer).

Failed experiments that would otherwise be repeated:

- The target loads `G->unk44` twice at the entry (the `& 1` test, then again for `flags`). Every plain spelling
  merges the two loads: a `flags` local, `G->unk44 |= 1` in place, a local pointer for the test and the body, the
  read after the m pointer load. A `volatile s32 unk44` member gave the two loads but cost delay slots elsewhere
  (volatile stores cannot fill them). The match keeps one volatile read, `if (!(*(volatile s32 *)&G->unk44 & 1))`:
  scaffolding, the one remaining guess.
- `t = G->unk60; G->unk5C = ...; G->unk60 = t + 25.0f;` without the pointer copy reloads `G` after the byte store
  (5095 against 4320); a pointer held over the run without the swap (`global_pointer_run`'s children) improved nothing. Only the two together.
- A `s32` temp reused for the `unk51 == 3` test and the later decrement moved the byte load above the stores (the
  scheduler's set-once boost no longer applies) but cost more elsewhere; with the volatile entry read the load
  lands right anyway.
- `prove_chain --families all` from the saved best: 4641 -> 4516 (two small steps), nothing structural.

What is controlled evidence and what is one function:

One function. The byte-store rule is read from this function's target (every reload of `G` follows a byte store;
float and word stores never cause one) and from the compiler's output for the candidates; it is a hypothesis about
SN GCC 2.8.1's alias handling, not read in its source (none is public).
