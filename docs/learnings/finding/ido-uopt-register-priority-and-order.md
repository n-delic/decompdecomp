---
title: IDO uopt colours values in priority order (non-leaf) or first-appearance order (leaf), each into its cheapest register
kind: finding
compiler: IDO 7.1 -O2, IDO 5.3 -O2
evidence: controlled
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

- Homemade functions, `ido-7.1` and `ido-5.3` with `-O2 -mips2 -G 0 -non_shared`: a leaf with two loop accumulators,
  and a non-leaf whose loop counter, a loop-carried value and a loop constant are live across `jal`.
- The rule comes from uopt's register allocator (`globalcolor`, `compute_save`, `cupcosts` in uoptreg2.c of the
  n64decomp/ido decompilation of IDO 7.1's uopt) and was checked against the real compiler's own debug listing:
  ido-static-recomp's uopt rebuilt with `ecvt` implemented (its libc shim asserts there) and run with
  `-zdbug:5` (every live range's `adjsave`) and `-zdbug:6` (the order ranges were assigned, and the register). The
  rebuilt uopt writes byte-identical ucode to the installed one, with and without the listing.

The rule:

- uopt (not ugen) allocates every value that lives across basic blocks: variables, and expressions it keeps in a
  register (a loop constant, a hoisted address). ugen gives the rest, the temporaries inside one block, `$t6`-`$t9`
  (`$14`, `$15`, `$24`, `$25`) and leftovers. uopt's registers, in the order it tries them: caller-saved
  `$v0 $v1 $a0-$a3 $t0-$t5` (and `$ra` in a non-leaf), then callee-saved `$s0-$s7 $fp`. Floats: `$f0 $f2 $f12-$f18`,
  then `$f20-$f30`.
- **The register a value gets** is the one with the lowest cost, the first one tried on a tie. Cost: one move
  (times the block's frequency) for each call the value is live across, in a caller-saved register; a tenth of a
  move per block where the value is tied to another register (an argument arriving in `$a1` prefers `$a1`, a return
  value `$v0`); and, the first time a callee-saved register is used in the function, `0.25 × number of blocks`
  (clamped to 4..60) for saving and restoring it. So a value live across a call takes the lowest unused `$s`
  register, and one that isn't takes the lowest free caller-saved one.
- **The order values are coloured in** decides who gets the lower register:
  - In a **leaf** function nearly every range is "unconstrained" (fewer neighbours than registers), and they are
    coloured in *bit-position order*: the order the values first appear in the ucode, which is the order the C
    first assigns or reads them. Declaration order doesn't count.
  - In a **non-leaf** function the ranges are coloured highest *priority* first:
    `adjsave = Σ over the blocks it lives in of (loads + stores) × 10^(loop depth) − moves for reloads/spills,
    divided by its size`, where size = blocks it lives in + blocks it only reaches, compressed above 2 as
    `(n − 2) / 4 + 2` (integer). Doubles count twice. Ties keep the lower bit position (first appearance).
    A range with priority ≤ 0 stays in memory; one whose priority × size isn't above its cheapest register's cost
    is split.

The source change, and the measured result before and after:

- Leaf, accumulators `s` and `t` updated in a loop: `s = 0; t = 1;` gives `s` `$v0`, `t` `$v1`; swapping the two
  assignments (`t = 1; s = 0;`, nothing else) swaps the registers. Same on IDO 5.3 and 7.1. The debug listing shows
  the swapped bit positions (0 and 3) and "assigned (unconstrained)" in that order.
- Non-leaf, `for (k = 0; k < 10; k++) y += h(y);`: the listing gives `k` 15.5 (31 weighted uses / size 2),
  `y` 10.67 (32 / 3), the constant 10 5.0 (10 / 2), coloured in that order to `$s0`, `$s1`, `$s2`. Giving `y` more uses
  in the loop (`y += h(y) + y * y;`) was predicted to put `y` first; it did: `y` `$s0`, `k` `$s1`. Same on IDO 5.3.

How to use it on a register-only near-match:

- Two values swapped between registers in a leaf: swap the order of their first assignment or first use.
- Two `$s` registers swapped in a non-leaf: change the weighted use counts (an extra use inside the loop counts 10;
  a value read once more in the loop overtakes one that isn't), or how long the value lives (a shorter range, fewer
  blocks, has a higher priority per use).
- A value in `$s` that the target keeps in `$v`/`$a`/`$t` (or the reverse): it is (or isn't) live across a call; a
  value the target keeps in memory has a priority of 0 or below (too few uses for its reloads).
- `compiler_passes(passes=["ugen"])` shows the registers uopt and ugen chose before as1, so you can see the order.

Failed experiments that would otherwise be repeated:

- decompals' ido-static-recomp uopt aborts on `-zdbug:5`/`-zdbug:6` (`wrapper_ecvt` asserts). The
  RetroReversing/ido-static-recomp v1.2-rr builds (the "IDO allocation listing" tools) implement it, and
  `compiler_passes` prints the table from them. `cc -Wg,...` is not ugen's pass letter: use `-Wc,-l,FILE` to keep ugen's assembly (IDO 5.3
  keeps none with `-keep`).

What is controlled evidence and what is one function:

- Controlled: in each pair, one aspect changed (assignment order; uses in the loop), the compiler's own listing
  showed the priority or order the rule predicts, and the registers moved as predicted on both IDO versions. The
  formula is read from a decompilation of IDO 7.1's uopt, not a matching one; IDO 5.3 agrees on these four cases only.
- Not checked: `-O3` (o3opt costs every register by `cupcosts` and reads the callee's registers), feedback
  (`-feedback` replaces the loop-depth frequencies), floats, and the live-range splitting path.
