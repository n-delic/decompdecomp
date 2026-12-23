---
title: A 751-instruction race setup: if/else stores for a reread global, a post-decremented countdown fill, a table read as an offset member, chained zero stores (KMC GCC 2.7.2 -O2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

An N64 racing game's race-setup routine, 751 instructions, `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2` (the function's
own profile; no profile change). Two `u8` parameters and a `u8` result (both callers mask `$v0`). Two loops over racer
records (0x2C8 and 0x8B4 bytes, the siblings' `RacerRec`/`RacerState`), one `s32 i` held in `$s1` for every loop of the
function, then a chain of calls and colour-table calls with seven arguments. Frame 0x58 with `$s0..$s6`.

The source change, and the measured result before and after (scores, the judge used):

m2c's draft and earlier agents' edits sat at 18190 (a closer 15535 under `-O3 -funsigned-char` was a dead end). Written
again from the target with the records, the first typed compile was 2883. Five edits then made it exact; each is needed
(the app's judge on the matched source with only that edit undone):

- A u16 table read inside the second loop, `D_T[g * 0x28]` (symbol at offset 0), hoisted the symbol's address into a
  saved register (`$s7`, frame 0x60). As a record member at a nonzero offset, `D_B[g].start` (B below T), the address is
  `sym+off` and stays `lui $at; addu; lhu %lo` in the loop, as the target has it: 763 -> 0.
- `G = (c) ? 16 : H;` sign-extended the stored register for later reads; `if (c) { G = 16; } else { G = H; }` keeps one
  cross-jumped `sb` after the join and reloads `G` with `lb` as the target does (`volatile` reloads every read: 8515):
  865 -> 0. decomp-repair rule `ternary_store_if_else_arms`.
- A pointer stepped over a 0x30-byte table (`p++`, `p->slot`) as `TABLE[i].slot`: the `la` of the table moves after the
  loop's constants as in the target: 420 -> 0 (the repair list's stepped-record-pointer request covers it).
- `for (i = 7; i >= 0; i--) { A[i] = 0; }` as `i = 7; while (i >= 0) { A[i--] = 0; }`: only the post-decremented
  subscript is strength-reduced into the target's decrementing pointer: 710 -> 0. decomp-repair rule
  `countdown_fill_postdec_subscript`. (A sized array, `u8`, or a `do`/`while (--i >= 0)` change nothing: 1130.)
- Two zero stores in one guarded block re-read the slot byte between them; chained, `S[x].w = R[x].w = 0;` (right one
  stored first), load it once: 125 -> 0.

Failed experiments that would otherwise be repeated:

`volatile` on the reread global (8515); the countdown loop as a sized or unsigned array, or as `do { } while (--i >= 0)`
(all 1130).

What is controlled evidence and what is one function:

Each score is one edit undone from the exact source, judged by the app's judge-worker; the two rules' children from
those sources are identical to the exact source. All five come from this one function.
