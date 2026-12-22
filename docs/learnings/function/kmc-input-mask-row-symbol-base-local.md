---
title: A row pointer's symbol in a local of its own escapes sched.c's once-set boost; m2c's store cursor and comma mask undone (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 192-instruction N64 per-player input-mask setup (an N64 racing game), KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`.
It clears a 21-word row of a record table (`D + arg0 * 0x54`), then switches on a mode: three cases store constants and
masked button words into fields of that row; the loop case fills all 21 words with `w & (1 << i)`, where `w` is either a
word of a 0x5DC-byte record (`D_80168F88[arg0]`) or a word read through the first member of a 0x30-byte record table
(`gLookupTableA`, a `void *` in the header), chosen by a byte of another 0x30-byte table and a halfword lookup.

The source change, and the measured result before and after (scores, the judge used):

All with the app's exact judge, from the saved m2c draft (2185):

1. `*(s32 *)(gLookupTableA + temp_a1)` read through the symbol's address, `*(s32 *)((s8 *)&gLookupTableA + temp_a1)`:
   the target has `lui; addu; lw %lo(gLookupTableA)`. 2185 -> 1485 (decomp-repair rule `symbol_address_indexed_load`).
2. `*(s32 *)((s8 *)D_80168F88 + arg0 * 0x5DC)` in the loop as a record array element, `D_80168F88[arg0].w`: loop.c then
   hoists only the product and the load keeps `%lo(D_80168F88)($v0)` (the byte sum hoisted the whole address).
   1485 -> 895 (decomp-repair `temporary_hoist` already reaches the same score from the draft).
3. m2c's store cursor (`*(s32 *)p = v; i += 1; (s8 *)p += 4;`) as the counter's subscript, `((s32 *)p)[i] = v;`, p set
   once before the loop: 895 -> 225 (rule `cursor_store_counter_subscript`).
4. m2c's `if (A || (v = 1 << i, B)) { w = X; v = 1 << i; } else { w = Y; }` with the mask set in both arms and not in
   the condition: the early comma made `1` a loop invariant met before the record read. 225 -> 165
   (rule `comma_assign_both_arms`).
5. One counter variable for the clearing loop and the fill loop (m2c had `var_a2` and `var_a2_2`, both `$a2` in the
   target): the second counter took `$a1` because the incoming `arg1` prefers it. 165 -> 120 (`loop_counter_reassign`,
   `loop_counter_merge`, `disjoint_local_merge` already offer it).
6. The last rows: `lui/addiu` of the row's symbol placed right before `addu $a0, $v0, $v1` where the target builds it
   before the `x * 0x54` shifts. sched.c's `adjust_priority` raises an insn to the top priority when `birthing_insn_p`
   holds (its destination is live and set exactly once), so in the backward schedule the expression's symbol load is
   launched as soon as the `addu` is scheduled. A user variable holding the symbol is not boosted the same way and lands
   where the target has it: `base = D_800AAE58; ... var_a0 = base + arg0 * 0x54;` (or the same in a nested block,
   `{ __typeof__(D_800AAE58 + 0) D_800AAE58_base = D_800AAE58; var_a0 = D_800AAE58_base + (arg0 * 0x54); }`):
   120 -> 0 (rule `symbol_row_base_local`, decomp-repair #4315 with the three rules above).

With the four rules the library's own greedy chain goes from the draft to 0: `temporary_hoist` 1145,
`symbol_address_indexed_load` 895, `cursor_store_counter_subscript` 225, `symbol_row_base_local` 105,
`comma_assign_both_arms` 45, `disjoint_local_merge` 0. Without them it stalls at 1110.

Failed experiments that would otherwise be repeated:

- Spelling the row store as any subscript of the symbol (`((s32 (*)[21])D)[arg0][i]`, `*(s32 *)(D + arg0 * 0x54 + i * 4)`,
  a typed `R54 D[]` member, four regroupings): all compile alike; loop.c reduces `arg0 * 0x54 + i * 4` and adds the
  symbol's register in the loop (475 with the shared counter, 1995 with a store in each arm).
- The row pointer from the symbol expression, before the loop or assigned in the loop (`p = D + arg0 * 0x54`, the
  array-row cast, `(s32) D + ...`): 120 each; the expression's symbol load is the once-set insn.
- `p = D; p += arg0 * 0x54;` (one variable set twice): 270, the symbol then goes to the top of the block.
- Every order of the three statements before the fill loop, `i++` against `i += 1`, `D_800954D1[temp_a1]` against the
  byte cast: identical instructions (165).
- The clean `for` loop with the `arg0 * 0x30` index written at each use instead of the shared `temp_a1`: 3975 (both
  table addresses hoisted whole).

What is controlled evidence and what is one function:

One function. The scheduling cause of step 6 is read from sched.c (`birthing_insn_p`, `adjust_priority`) and from the
`-dS` order of the 120 sources, not from a reduced program.
