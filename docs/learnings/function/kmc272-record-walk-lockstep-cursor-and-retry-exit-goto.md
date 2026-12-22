---
title: a record walk m2c split into two lockstep cursors, and a retry loop that exits to the if/else join with a goto (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function looked like: an N64 race-setup loop of 150 instructions. It fills eight 7-byte records: a colour
byte at +0, an id at +4, two flag bytes at +5 and +6. A random id is retried until no earlier record has it
(`(u32) randomFloat(n)`, kept as a `u8`). The target walks two registers: `$s3` is the record base, used only for the
colour store, and `$s0 = $s3 + 5`, made before the loop and read at -1/0/+1. Constants are hoisted into `$s5`..`$s7`,
`$fp` (0x80000000) and `$f20` (2^31). The retry loop ends `beql $s1, $v1, join` (the join's first store in its slot),
then `j top; nop`.

The source change, and the measured result (app judge-worker `fast_judge.py`, confirmed with `compile_and_diff`).
The saved best was 4820: m2c's `s3 = &D; s0 = &D + 5;` cursors, the `if (f >= 2147483648.0f)` expansion and a do-while.
- One typed record (`{ u8 color; u8 pad[3]; u8 id; u8 b5; u8 b6; }`) walked by a pointer, with `p->id`, `p->b5`,
  `p->b6`, `p->color` and `p++`: 540. Indexing instead (`p[i].b5`, or `D[i].b5` with no pointer) gives one shared
  register or `lui $at; addu` addressing (3280, 6865). Two explicit cursors make loop.c reduce `q[1]` into a third
  register (2660, 3370).
- `(u32) randomFloat(..)` for m2c's expansion: worth 1166 alone (reverted from the exact source). The library's
  `float_to_u32_collapse` does it.
- The first arm's test as `i < playerCount` with the 8 first: 210 alone (`branch_orientation`).
- `for (i = 0, p = D; i < 8; i++, p++)`, the start and the step in the header after the counter: 20 alone
  (`for_tail_step_to_header`, `stepped_start_into_for_header`).
- The retry: `for (;;) { ...; for (j = 0; j < i; j++) { if (v == D[j].id) break; } if (i == j) goto done; }` with
  `done:` at the if/else's join (before the shared `p->b6 = 0; p->b5 = 0xB0;`): 460 -> 0. GCC 2.7.2's jump pass folds
  `beq end; j top; end:` into `bne top` while the loop's own exit label follows the back jump. Exiting straight to the
  join leaves the else arm's label there instead, so the beq and the unconditional j stay
  (decomp-repair rule `then_arm_do_while_exit_goto_join`, #4542).

Failed experiments that would otherwise be repeated: `do { } while (i != j)`, `for (;;)` and `while (1)` with `break`
in either operand order (all 460), a backward `goto retry` (490), and the shared tail written into both arms (515). A
block-local `u8 *q = &p[i].b5` and `&p->b5 + i * 7`-style spellings compile identically: loop.c never makes
`giv + 5` a giv of its own in 2.7.2.

What is controlled evidence and what is one function: the fold is controlled. With everything else exact, the two
lockstep byte cursors score 2915 and one `u8 *` with `p[4]`, `p[5]`, `p[6]`, `p[0]` scores 80, then 0 with the start
and step in the header (`stepped_start_into_for_header`, extended to `p += 7` in decomp-repair #4545; the fold itself
is repair request 1797962687-0570). The exit `goto` is one function.
