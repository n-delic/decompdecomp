---
title: A fenced constant written in a scratch local gives that local the hard-register conflict it needs
kind: function
compiler: SN64 GCC 2.7.2 (sn-n64-272-0001) -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-06
---

What the function (or case) looked like and the exact compiler and flags:

A 175-instruction N64 race-object setup (a `switch` on a state, SN64 GCC 2.7.2 build 0001, `-G0 -mips3 -O1 -mgas -meb
-mhard-float`, the compiler map's profile for that range; the project's default GCC 2.8.1 profile stays at 140).
Case 7 computes a size `v = d * 0x4B; temp_v0 = v; temp_v0 = v / 0x1000;` and passes `(s16) temp_v0` twice; a later
block computes `hpu & 3`. The target has the product and quotient in `$a2` (the call's third argument), the division's
rounding temporary in `$v0`, and `hpu & 3` in `$a0`.

The source change, and the measured result before and after (scores, the judge used):

- Start (the brief's "closer attempt"): 15, `hpu & 3` in `$a2`, because m2c wrote it in `temp_v0`, the size's local.
- `hpu & 3` in its own local: 25. The size pseudo (74) now has hard-register preferences `$v0 $a2` (`$v0` tied from
  the product's last `subu`) and no conflict with `$v0`, so global.c gives it `$v0` and the rounding temporary `$v1`.
  Before, its `hpu & 3` web was live where `$v0` is busy, which removed `$v0` from its choices.
- Writing case 8's fenced constant (`do { t = 9; } while (0); setObjectSize(p, t, t);`) in `temp_v0` instead, with the
  fence moved above the case's `arg0->f1F4 = 0x1F0` store (which goes through `$v0`): the pseudo is live across a `$v0`
  use again, takes `$a2`, and the 9 lands in `$a2` where the target has it. With the split: 0 (isolated judge and the
  app's `suggest` recheck, which saved the per-function profile). Without the split, or with the fence left in place
  or placed after the store: 15 / 235.
- decomp-repair `fenced_constant_web_donor` emits the combination as one child (split one web of the donor, donate the
  fence, hoist it to each earlier place in its statement run).

Failed experiments that would otherwise be repeated:

- Every assignment of `hpu & 3`, `(s16) hpu`, `q` and `y` to the locals `v`, `d`, `temp_v0`, `temp_a2_*` and fresh ones
  (52 combinations): 15 at best.
- Case-7 spellings (`v = v / 0x1000`, `(d * 0x4B) / 0x1000`, `/=`, an `s16` size local, the rounding written out as an
  `if`): 25 to 525; the written-out `if` changes the code (320).
- Re-reading the result after the call (`temp_v0` used later so cse keeps it canonical): 20, wrong register for `q`.
- prove_chain `--families all` under this profile from the 15 source: nothing in the first 400 children.

What is controlled evidence and what is one function:

One function. The rule (global.c skips a preferred hard register that is live during the pseudo's life; a value's
web elsewhere, or a donated constant, can supply that conflict) is read from the dumps (`-dl -dg` of cc1n64.exe under
wibo: preferences `2 6` without the conflict, `6` with it), not from a controlled sweep.
