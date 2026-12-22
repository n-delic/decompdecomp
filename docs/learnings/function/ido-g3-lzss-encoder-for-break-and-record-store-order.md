---
title: IDO -g3 -O1: an LZSS encoder's read-in-test loops as for/break, chained channel stores reversed, record runs value-first, and data inside splat 'function' symbols as D_<addr>
kind: function
compiler: ido-7.1 / ido-5.3 -g3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-22
---
What the function (or case) looked like and the exact compiler and flags:

Six functions of one N64 racing game, all at `-g3 -O1 -mips1` plus the project's usual IDO flags. They had sat on `-O2 -mips2` saved bests.
- An LZSS encoder (296 insns, ido-7.1). It is Okumura's `Encode()` with getc/putc/InsertNode/DeleteNode as calls.
- Two menu title faders (248 and 188 insns, ido-5.3).
- A three-record setup (92 insns, ido-7.1).
- A two-state stick-calibration screen (284 insns, ido-7.1).
- A sprite-layer loader adapted from its matched sibling (327 insns, ido-5.3).

The source change, and the measured result before and after (scores, the judge used):

All scores are from fast_judge with the profile named. Each match was then confirmed with an exact compiler_experiments trial and `suggest`.

- **The encoder, read in the loop test.** `for (i = 0; i < n && (c = getc()) != EOF; i++)` scores 2650. Written as `for (i = 0; i < n; i++) { if ((c = getc()) == EOF) break; ... }` for both loops (the first fill loop too), it scores 20. With the read in the test, IDO calls the reader at the loop head and again at its foot. The target reads once at the top and tests the bound at the bottom (`bnez $at`). Rule `for_and_assigned_test_break` (decomp-repair #4379).
- **The encoder, index steps on one line.** `s = (s + 1) & (N - 1);  r = (r + 1) & (N - 1);` written on one line, as Okumura does, takes it from 20 to 0. On two lines the second `andi` is scheduled before the first store. `postinc_store_mask_line_join` gained that site (#4379). The frame needed `s32 pad[2];` after the locals (8 bytes the target leaves unused).
- **A fader, the colour chain.** `b = g = r = byte` was wrong: a chain stores its last target first, and the target stores `b` (0x22) first. `r = g = b = byte` matches (20 -> 0). Rule `sibling_member_chain_reverse` (#4383). Before that, `call_arg_li_zero_float` turned the `0` arguments into `0.0f` with a float prototype (420 -> 20): `addiu $a1, $zero, 0`, not `move`, is a float zero passed in an integer register.
- **The other fader, the grey reset.** `blk.b = v;` then `blk.r = blk.g = blk.b;` had to share one line (as a macro's body would) for the `sb` to sink below the next address (300 -> 0). The existing `readback_store_line_join` makes exactly this child.
- **The record setup.** Each record's value fields (`v = U[k]; f = 150.0f;`) are stored before its flags, byte and link (7665 -> 0). Adjacent swaps are each worse alone, so `independent_statement_swap` stops at 4225. Rule `member_store_run_tail_first` (#4386).
- **The calibration screen, data inside "function" symbols.** splat named three data regions after functions. `SYM + 0x12C + i*2`, `*(f64 *)(SYM + 0x1A0)` and `SYM + 0x3C` are relocated by the target as `%hi/%lo(SYM+K)`: each is a symbol of its own. Neither a struct member nor `(&X[K])[i]` keeps the offset in the relocation. `extern s16 D_<addr>[]` (the app resolves `D_` names by address) and `extern f64 D_<addr>;` scalars (an `f64[]` builds the address with addiu) take it from 6830 to 234. A `u16 flags` local read twice in an `||` cost a frame word: read the record twice instead (234 -> 0). Also a `switch`, not if/else, since the target keeps the value in `$s0`. This went on the repair list (1797947983-fc72): rules cannot compute `SYM + K`'s address.
- **The sprite-layer loader.** The matched sibling's C and compiler (ido-5.3: 7.1 gave 1050) gave 225. `sp44 = 1;` moved above two global stores gave 0. `store_run_order` finds it (prove_chain, one step).

Failed experiments that would otherwise be repeated:

- **A distance helper** (`sqrt(dx*dx + dz*dz) / 8`, 79 insns) stays at 235 under both IDOs at -g3 -O1. The target reloads `dx` from its frame slot inside the `dz` statement's load-delay slot, and about 50 spellings did not place that load:
  - comma forms, assignments inside the argument, the `(dx = ...) * dx` form (it reproduces the slot but moves dx to `$f20`);
  - casts, records, `*&dx`, `dx -= b->x`.
- **A short angle helper** that keeps fixed register roles, clobbers a live `$f4` and reloads it, returns 0 with `li` and homes `$a1` without reading it. Its unit neighbours are hand-written (fastSin, fastCos, a sqrt through `$f14`). It was set aside as hand-written assembly, not matched.

What is controlled evidence and what is one function:

- The -g3 line effects (two statements on one line scheduled as one) are the same behaviour as `ido-as1-line-numbers-order-same-line-stores`. Here they are seen on three more functions.
- The relocation rule for `SYM + K` holds for every spelling tried on one function. The chain-order and for/break results are each one function, judged and recorded at 0 in the app.
