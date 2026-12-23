---
title: KMC GCC 2.7.2 standings update - a literal bound in a register, loop.c's hoisting rules and a table limit read first
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

A 512-instruction N64 record-table update (KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2`): a loop adding a byte table
into eight 0x18-byte records, a fill of an index/key buffer (the key in one mode is a race time converted to minutes,
seconds and hundredths with GCC's float-to-unsigned sequence and added to a packed word `min << 26 | sec << 14 | hun`),
a selection sort, a rank loop, then a five-arm switch whose arms step a counter against a limit. The saved best was
m2c's draft at 12070. The fill and sort are byte for byte a matched sibling's C (`sortStandingsOrder`): find it first.

The source change, and the measured result before and after (scores, the judge used):

App judge (`fast_judge.py`, confirmed with `compile_and_diff`):
- Typed rewrite from the target, the sibling's sort pasted in: 12070 -> 4490 at the first compile (the frame, `$s3`
  as `mfhi`'s register and the float conversions already right).
- The key stored per arm in struct form (`standingsSortBuf.key[i] = ..` in each arm; cross-jumping makes one `sw`):
  4260 -> 3980.
- A pointer local set in both arms (`tbl = arg0;` / `tbl = gColorLookupTable;`): 3980 -> 3575. loop.c moved the
  global's load out of the loop (movable, savings 1, lifetime 8 >= insn_count / threshold); set twice it is not movable,
  while `playerCount < 2` read in the other arm is still hoisted as the target has it.
- `(p + p[K])[J]` and `markSaveRange(p + (p[K] + J), 1)` (decomp-repair `subscript_sum_base_first`, `reassociate`),
  `markSaveRange(arg0 + (mode * 0xC0 + 0x3C), 0xC0)`: -> 1425.
- The rank store as a nested record member, `((Save *) arg0)->blocks[gDisplayMode].e[idx].rank = i + 1;`: 1425 -> 1215.
  A MEM_IN_STRUCT store with a varying address does not conflict with a fixed scalar load (sched.c `true_dependence`,
  not QImode), so loop.c hoists `gDisplayMode`; get_inner_reference gives `idx*0x18 + mode*0xC0` then `+ arg0`.
- The first loop's bound as a variable, `n = 8; for (i = 0; i < n; i++)`: 1215 -> 755. The target has `addiu $a3,
  $zero, 8` in the prologue and `slt $v0, $t2, $a3`: cse folds the value into the entry test but loses it at the loop
  label, so the bottom test compares with the register (decomp-repair `literal_loop_bound_register_local`).
- The three sums into fresh locals (`m = (w >> 26) + min;` ...): 755 -> 200; the packed word's local split per loop
  (one local in two loops is one global pseudo; block-local, `w & 0x3FFF` reuses its dying register): 200 -> 180.
- The last arm, `if (++p[0x523] == T[p[0x524] * 33])` written `cnt = p[0x523] + 1; limit = T[..]; p[0x523] = cnt;
  if (cnt == limit)` with `s8 cnt` and `s32 limit`: 180 -> 0 (decomp-repair `preincrement_compare_loaded_limit`).
  GCC expands the table operand as a MEM and loads it only when the compare needs it, after the pre-increment's store.

Failed experiments that would otherwise be repeated:

- A local `players = playerCount` for the `i == 1 && playerCount >= 2` test: fold merges `&&` of two simple operands
  into `and` (`xori; and`), 4810. The target's unmerged test reads the global.
- Index-first spellings of the global's read (`(idx + G)[0x50]`, `G[idx + 0x50]`): identical code (3980).
- For the last arm: operands swapped, `(s32)` cast, `(x = x + 1) ==`, `*(&T[..])`, a `[][33]` table, `p[K]++;` on its
  own line: identical (755 at the time). `s8 limit` 935, `s16 limit` 475, `s32 cnt` 1000.

What is controlled evidence and what is one function:

One function; every score is the app's judge. Each of the last five edits reverted alone from the match: subscript
20, call-argument grouping 480, block-offset grouping 120, the loop bound 600, the limit locals 180. The loop.c and
true_dependence readings are from the dumps (`passes.py`, `.loop` "moved to"/"not desirable" lines) and GCC 2.7.2's
`loop.c` move_movables and `sched.c` true_dependence source.
