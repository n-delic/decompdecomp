---
title: KMC GCC 2.7.2 -O2, an || chain's parameter test grouped with the && after it keeps its own branch
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

A 200-instruction N64 palette loader (gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2). It copies a 0x200-byte byte record
from a global into the frame (GCC's block move: `or; andi 3; beqz`, an `lwl`/`lwr` loop and a `lw`/`sw` loop), picks two
colours from either a tint table or a save entry, builds a table, then copies the record out through a pointer. The
colour choice branches on every test: `bne` on a global, `beq $v1, $v0` on another global against 2, then
`beql $v0, $zero` on the `s16` parameter, `bne` against the first global, `slti` on a count.

The source change, and the measured result before and after (scores, the judge used):

- m2c's word-copy loops written as the record assignments they are (`typedef struct { u8 b[0x200]; } Blk200;`,
  `table = gSoundBankBlock;`, `*gLoadBlocks[racer].palette = table;`), with records for the save entry (`u16` colours at
  0xC/0xE of a 0x18-byte entry, 8 to a 0xC0 block behind a 0x3C header), the asset and the load block, `u8` colour
  parameters (the callers mask them): 13069 -> 940 at the first compile (fast_judge, the app's judge).
- The only rows left were the condition: ours `sltiu $v1, $a0, 1; xori $v0, $v0, 2; sltiu; or; bnel` where the target has
  two branches. `if (A != 1 || B == 2 || racer == 0 || (racer == A && n >= 2))` written
  `if (A != 1 || B == 2 || (racer == 0 || (racer == A && n >= 2)))`: 940 -> 0, confirmed by the app.

Reading (hypothesis from fold-const.c, consistent with the rows): `fold_truthop` evaluates the right-hand comparison of
an `||` unconditionally when its operands are simple (`simple_operand_p`: a parameter or local and a constant; globals
are not simple), BRANCH_COST >= 2. The left-nested chain is `((A || B) || racer == 0) || (...)`, so `racer == 0` is a
simple right-hand side and is or-ed with `B == 2`. Grouped to the right, each `||`'s right-hand side is an `||` or
`&&`, never a comparison, and nothing folds. decomp-repair rule `or_simple_compare_tail_group` (#4792) does it; the `&&`
twin is `andif_simple_compare_nest`.

Failed experiments that would otherwise be repeated:

- The same condition as one `&&` chain with the arms swapped (`if (A == 1 && B != 2 && racer != 0 && (racer != A || n < 2))`):
  2200, the `&&` of the two simple tests folds the same way (`sltu; and`).
- `if (!(that && chain)) { tint } else { lookup }`: 940, unchanged.
- Grouping every level (`A || (B || (C || (D)))`) is also 0; grouping only the last two is the smallest change.

What is controlled evidence and what is one function:

One function. Both groupings were judged by the app's judge (fast_judge, then compile_and_diff for the 0); the
fold_truthop reading is from the compiler's source, not traced in dumps.
