---
title: KMC menu handler: settings arms through pointer locals, and a wrap test against a conditional bound
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

An N64 settings-menu handler of 675 instructions, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2` (its own profile,
unchanged). Its saved best was an untouched m2c draft at 28576. It has two block-move loops from rodata into the frame,
a two-page `u8 [2][10]` enable table, up/down loops over an `s16` cursor, and two jump-table `switch`es whose arms
each update one `s8` settings global by a direction of -1 or 1.

The source change, and the measured result before and after (scores, the judge used):

Scores from `fast_judge.py` (the app's judge worker), confirmed in the app (28576 -> 3035 -> 0).
- Rewritten from the target instead of tuning the draft: the two loops as struct assignments (`rect = D; spawn = E;`,
  the first local never read again), the table as `u8 [][10]`, the cursor globals `s16`, a 2-argument callee, and a
  callee with no prototype so its `u8` arguments are passed as loaded: 28576 -> 18685.
- The arms' globals through a pointer local (`p = &G; *p += dir; if (*p <= 0) { *p = 8; } ...`, `p = &G; *p ^= 1;`):
  the target addresses each through `lui; addiu` and 0-offset `lbu`/`sb`, and its arms share cross-jumped store tails
  (`sb $v0, 0x0($v1)` reached by `j` from five arms), which only one pointer local shared by the arms gives. Written
  directly, every access is `lui; lbu %lo(G)`: 18685 -> 3035.
- One arm re-tests the value after an inner branch merge; the target takes the address afresh at both merge labels.
  Its own pointer, re-taken after the merge (`q = &G;` at the end of the `else`), with the shared pointer for the inner
  test: 2215 -> 1555. Only with that arm off the shared pointer does the shared pointer get `$v1` as in the target.
- The wrap test of the down loop: `if (v >= (c == 0 ? 9 : 10)) { v = 0; }`, not `if (c == 0) { if (v >= 9) v = 0; }
  else if (v >= 10) v = 0;`. GCC folds the comparison over the `?:` and expands it in a jump context (`slti; beqz
  STORE; j SKIP` then `slti; bnez SKIP`); the nested form gives one shared `bnez`. 1555 -> 755 alone.
- A global read before and after two calls and stored at the arm's end, through a pointer local (`$s1` in the target):
  with the previous edit, 755 -> 0.

Failed experiments that would otherwise be repeated:

- `volatile` on the settings globals: 24435 (direct addressing stays, extra loads).
- A `static inline` helper taking `s8 *` for the wrap arms: 6430.
- `(c == 0 ? v >= 9 : v >= 10)` as the test: 160 above the conditional bound; `(c != 0 ? 10 : 9)`: 220 above.
- One pointer for the merge arm throughout (no re-taken address): 200 above.

What is controlled evidence and what is one function:

One function. The conditional-bound test is now decomp-repair rule `arm_bound_comparison_ternary` (decomp-repair
#5014); the pointer-local arms are on the repair list (an extension of `arm_global_store_pointer`, which only rewrites
a store after a call).
