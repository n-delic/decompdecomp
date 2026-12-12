---
title: A byte test's copy in a reused word local takes the test and the mask (SN64 GCC 2.7.2)
kind: finding
compiler: sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-12
---

What the function (or case) looked like and the exact compiler and flags:

This is the 1,012-instruction N64 actor update from `sn64-table-read-dead-address-sums.md`, compiled with SN GCC
2.7.2 (`-G0 -mips3 -O2`). It scored 42: the frame was `0xa8` against the target's `0xb8`, and two registers were
swapped in a goto loop that reads a byte script. The target emits `lb v1,1(p)`, compares v1 against -1, then does
`move a0,v1`. After that, `bgez a0` and `andi a0,a0,0xff` run on `a0`, and the stepped cursor `p + 1` is in `a2`. The
source used one `s8` local for the test and the mask, and an `u8 *` local for the cursor. With that source, the
test and the `andi` read `v1`, and the cursor landed in `a0`.

The source change, and the measured result before and after (scores, the judge used):

The arm of `if (c != -1)` was rewritten to start with `w = c;`, then `if (w < 0) ... (u8)w`. Here `w` is a word local
that the function already uses earlier, for the steering maths, and does not use again. The cursor was also kept in
another reused word local: `k = (s32)(p + 1); obj->cursor = (u8 *)k; ... (u8 *)k - p[2]`. The score went from 42 to
22 with every register right (the app's judge, `setup.py try`). What is left is the frame.

Why it works, from the pass dumps: cse's `make_regs_eqv` makes the new register the head of its equivalence class
when that register lives beyond the cse block and outlives the current head. A function-wide local qualifies, so the
later test and mask read the copy (`a0`). The cursor in a reused local inherits that local's conflicts. They keep it
out of `a0`, and global allocation gives it the first free register, `a2`.

decomp-repair's `narrow_test_wide_copy` family makes this rewrite: from the 42 source, one of its six children scores 22.
It ranks the candidate locals by m2c's register-named words (`var_a*`, `temp_a*` first), because the local's old
register pulls the merged pseudo toward it. `sp22`, `temp_v0_12`, or a local still used in the stretch just before the
loop gave 52 to 362. The copy alone, without the cursor, gave 137.

Failed experiments that would otherwise be repeated:

* A copy local declared in the block, or any `s16`/`int` retyping of the byte local, did not take the registers.
* Testing the `s8` local and masking the copy, and the three other mixes of the two (`x1`, `x6`, `x7`), scored 327 to
  337. They restored the loop's narrow `subreg` unused slot (frame `0xb0`), but moved the registers.
* Natural `for`/`while`/`do` loops, `*++cursor`, and top-tested loops with the copy as the loop test scored 547 to 1132.
* For the frame, `obj->s16field++` in place of `obj->field = old + 1` (where `old` is the earlier load of the same
  field) adds one unused slot through a narrow `HI` pseudo that combine keeps. It is code-neutral. Narrow retypings
  of every local (140 variants), `do { } while (0)` fences replacing the `volatile` re-reads, a byte local for the
  speed fields, and spellings of the turn-rate update did not add the second slot without changing code. The score has
  no frame-distance term, so neither prove_chain nor the permuter sees a step that adds one slot.

What is controlled evidence and what is one function:

This is one function, read from its own `.cse2`/`.flow`/`.greg` dumps. The `make_regs_eqv` rule is the compiler's.
The register-name ranking is a heuristic from this function.
