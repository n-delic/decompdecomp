---
title: SN 2.8.1 profile sweep: near-matches that needed a literal, a struct copy or a weight swap
kind: finding
compiler: sn-n64-281 -G0 -mips3 -O2
evidence: verified
date: 2026-12-14
---

What the function (or case) looked like and the exact compiler and flags: a sweep of an N64 bowling game's open
functions re-judged every saved attempt under SN GCC 2.8.1 `-G0 -mips3 -O2` (the functions were set to `-mfp64` or
KMC profiles) and found eight far closer than their saved scores (2315 -> 10, 375 -> 20, 310 -> 30, 1550 -> 60, ...).
The closest source was often an older attempt, not the saved best. Each was finished by hand under the new profile,
then the exact source was sent with `setup.py try`, a `compiler_experiments` trial run on that revision and the
trial applied with `suggest` at once (a trial with `old`/`new` patches, or one applied after other calls, was refused
as stale).

The source change, and the measured result before and after (scores, the app's standalone judge, SN profile):
- 221-instruction init list, 10 -> 0, and a 63-instruction scaler, 20 -> 0: `lui $at; lwc1 %lo(D)($at)` where ours had
  `lui $v0; lwc1 ($v0)`: `extern f32 D` read as a symbol, the target reads a float literal (`1.0f`, `11.545455f`). The
  existing `float_literal_global` does it when the app passes the pool words.
- 47-instruction float median, 30 -> 0: `fs0 = fs1 + fs0;` written `fs1 = fs1 + fs0;` (the sum takes the dying first
  operand's register) plus `do { fs0 = f(...); } while (0);` to keep the two saved float registers in place
  (rename alone: 80). decomp-repair `sum_into_dying_operand` (#3246).
- 117-instruction table walk, 60 -> 0: `p = (T) ((u32) arg0 + (u32) i * 20U)` commuted to `i * 20U + arg0` together
  with a triple `do { } while (0)` around `p += 0x14` peeled to one (swap alone 60, peel alone 5).
  decomp-repair `commuted_base_add_scope_peel` (#3246).
- 26-instruction allocator, 60 -> 0: `do { sum = a + b; } while (0);` keeps the add ahead of the global's `lui`;
  the existing `local_weight_ladder` finds it.
- 57-instruction save routine, 75 -> 0: two cursor-pair word loops (`W4` copies, `s += 0x10; d += 0x10;`, a tail copy
  after) are struct assignments of 0x1C4 and 0x5C bytes: `*(Block113_s32 *) (&D) = *(Block113_s32 *) (arg0 + 0x18);`.
  decomp-repair `cursor_block_loop_struct_assign` (#3246); `word_loop_struct_assign` only reads m2c's goto form.

Failed experiments that would otherwise be repeated: for the median, holding the sum in a fresh local (35), inlining
it (35), swapping declarations (30); for the 0x1C4 copy, every wrapper depth on the cursors (75). A 96-instruction
string insert stayed at 40 under the same profile: the loop counter (8 refs over 11 insns) outranks the store pointer
for `$v1` in global.c whatever wrappers, loop forms or types are used; the target gives the counter `$a0`.

What is controlled evidence and what is one function: each result is one function, judged by the app's standalone
judge and confirmed matched in the app; the families' children were judged from the pre-match source.
