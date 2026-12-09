---
title: An effect update's list guards reread the element, and its pool literals are written as literals
kind: function
compiler: sn-n64-281 -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: verified
date: 2026-12-09
---

What the function (or case) looked like and the exact compiler and flags:
A 561-instruction N64 effect update in an overlay linked without its KSEG0 bit (code at 0x802AF0B8, literal pool at
0x0021678C..0x00216810, read at ROM `(addr | 0x80000000) - delta`, the module's code delta, as
`split.unrelocated_data` does). A timer field counts down, then a `switch` on a signed state byte: two arms walk a
ten-entry part list (`list->parts[i]` at +0x30) updating each part, one spawns rings of particles in two counted loops
(`(f32) i` on a `u32` counter, so a 2^32 pool double), one spawns a burst; a cleanup loop walks the list again. The
function's own profile, unchanged.

The source change, and the measured result before and after (scores, the judge used):
Saved best 3650 (m2c draft with raw `*(f32 *)0x2167xx` reads held in hand-hoisted locals) -> 0 in the app
(`setup.py try`), by a rewrite from the assembly, then the edits below, each measured by removing it from the match
(fast judge, rows not counting display-only pool rows):
- Float literals for every pool word, `(f32) i` for the unsigned conversion. SN's assembler lays the pool out in
  code order (one entry per `li.s`, duplicates included), so the pool is right once the code is. Before the code
  is exact the app charges about 150 per pool row: count the real rows yourself.
- `func_8022B114(1, 90.0f, 15.0f, 20.0f)`: the target passes `mfc1 $a3, $f21`, the register a loop set to 20.0f for
  `sp20[1] = 20.0f;`. cse follows the loop's exit into the call and reuses it; loop.c then cannot hoist the load
  (its register is used after the loop), so it stays in the loop body as the target has it.
- `func_8011BA50(f32, f32)`: m2c's third argument was `$a0` set for the next call.
- Each list guard as `if (list->parts[i] != NULL) { p = list->parts[i]; ... }` (the target's `lw $a0, 0x30($s2);
  beqz $a0; ..; move $s0, $a0`), the cleanup loop too. Without it: 4, 44 and 7 differing rows.
- The rotated vector read into `x`, `y`, `z` after `func_80239AEC(&p->rot, m)` (target keeps them in $f3/$f5/$f4
  across the three stores through `p`; reading `sp50.x` each time reloads it): 35 rows without.
- The scale factor as a block-scoped local per arm (`f32 f = func_8011BA50(..)`): one function-level `f` is a global
  pseudo that is copied out of $f0 first: 66 rows without.
- The halfword at 0x216BC6 as `extern s16 D_00216BC6;` (`lui $v0; lh $a2, ..($v0)`); `*(s16 *)0x216BC6` gives
  `lui $a2; lh $a2, ..($a2)`: 2 rows without.
- Case 1's loop needed nothing special: a plain `for` whose `i++` reorg moved into the guard's delay slot. A user
  pointer walk (`pp = list->parts; .. pp++`) folds the 0x30 into the pointer instead.

decomp-repair `guard_member_reread` (PR 2852) now offers the reread when the local is shared by several guards (m2c's
single `p` for all three loops kept it from offering any) and all guards at once: from the shared-local form the
joint child is exact.

Failed experiments that would otherwise be repeated:
- `p = list->parts[i]; i++;` before the guard (m2c's order in case 1): the pointer's increment moves up with the
  counter's, above the guard (loop.c inserts a reduced giv's increment before its biv's increment); the target has
  it in the loop test's delay slot. Seen in the diff, not measured alone.

What is controlled evidence and what is one function:
One function. The ablations are single reverts from the exact source, judged with the app's fast judge.
