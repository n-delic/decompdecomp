---
title: An empty loop between two remainders keeps the target's copy of the local, and dead float products need a reader that dies after flow (KMC GCC 2.7.2 -O2)
kind: finding
compiler: KMC GCC 2.7.2 -O2 (-G0 -mips3 -mgp32 -mfp32)
evidence: verified
date: 2026-12-23
---

A 599-instruction N64 function, matched by hand from a saved best of 16214. It runs a per-player loop: an s16 local
`r = randomFloat(12.0f)` taken `% 2`, `% 3` and `% 4`, two max-finding loops over a sensor record array, two switches
on a state array and one on a byte member. KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2 (the function's own profile,
unchanged). Scores are the app's judge (fast_judge, then the app's exact submit).

## The remainder copy (120 -> 0)

The target rounds `r % 4` through a copy of `r`: `move $v0, $a1; bgez $v0; move $v1, $v0; addiu $v1, $v0, 3`, then
subtracts from the original `$a1`. Ours rounded `$a1` itself. The dumps say why:
- CSE1 makes the copy: the `% 4` re-extension of `r` (pseudo 151) becomes `151 = 122`, the first extension.
- CSE2 (`-frerun-cse-after-loop`) then propagates 122 into the branch and the bias, because `make_regs_eqv` keeps 122
  canonical: it lives longer, to the subtraction.
- In the target, CSE1 never linked the two extensions. Combine folds `(x << 16) >> 16` of an already sign-extended
  value into a plain copy, and combine runs after CSE2, so nothing propagates it.

`do { } while (0);` between `sndB = (r % 3) ? 8 : 5;` and `quarter = r % 4;` gives exactly that. Its
NOTE_INSN_LOOP_END ends CSE1's block (`cse_end_of_basic_block` stops there unless after_loop), and CSE2 ignores the
note. Placement matters:
- After the `% 3` statement: 0.
- Before it, or around the `% 4` statement: 120.
- Around the `% 3` statement: 340 (the two sound locals swap registers).
- Around the `% 2` statement: 260.

decomp-repair rule `pow2_remainder_cse_fence` (PR #4860) makes this child, guarded on the target's copy.

Failed spellings for the copy, all 120 or worse:
- late SImode uses of `r` after the `% 4` (`thr = r;`, `j = r + 1;`, a float copy);
- `r - (r / 4) * 4` (it made the move but scored 325);
- copies through another local, s32 types for `r` or `quarter`;
- every `sndB` form: if/else, an inverted test, a switch, a goto.

`prove_chain.py --families all` stopped at its 400 cap with nothing better.

## Dead float products (840 -> 120)

The target computes `max * 0.01f` and `max * 0.001f` and never reads them. flow's `insn_dead_p` deletes an unread
set, so the product needs a reader that lives through flow and vanishes later:
- `thr = max * 0.01f; if (thr < 0.0f) { j = 1; }`: jump2 deletes the emptied branch with its compare
  (`delete_computation`), and the `mul.s` stays. The reader in the same block also makes sched's `rank_for_schedule`
  put the `mul.s` early, as in the target. 840 -> 620.
- The same nested in `if (max > 0.0f)` for the second product: 620 -> 120.
- `j = (u32)thr;` after the loop that overwrites `thr`: fixuns expands into a compare and branch, so the product
  survives. Only one such conversion is allowed: with two, loop.c hoists the 2^31 constant into `$f24` (frame 0x60),
  which the target doesn't have.
- An unused `u32` result, a narrowed result and a conversion in the same block were all deleted.

Removing any of them from the final source costs 757, 500 and 500. The keep-alive analysis is queued for a
decomp-repair builder (request 1797999704-f85c): it has to read which `mul.s` the target leaves unread.

## Switch dispatch

- GCC 2.7.2 merges adjacent cases into one range node only when they share a label (`group_case_nodes`). A range
  counts twice in the compare-tree versus jump-table choice (`count` < 5 gives a tree).
- So writing a case label as its own arm with the body repeated (`case 1: body; break; case 2: case 3: body;
  break;`) changes the dispatch, and cross-jumping merges the bodies back.
- Two such splits: 3145 -> 1220 -> 0 at the end of the chain, and 4890 -> 2345 earlier.
- decomp-repair rule `case_group_first_label_split` (PR #4862).
- `state = D[i] += 3;` as `D[i] += 3; state = D[i];` was 2345 -> 2340: rule `chained_compound_assignment_split`
  (PR #4865).

## What is controlled evidence and what is one function

Everything here is one function, each edit measured alone against the final 0 source. The mechanisms (the CSE
block end at a loop note, combine after CSE2, flow deleting unread sets, jump2's `delete_computation`) are read from the
compiler's source and pass dumps, not tested on a controlled toy.
