---
title: an exchange sort whose swap sits in both arms of a mode test (cross-jumped), interleaved, after a loop whose element-pointer stores keep a global from being hoisted
kind: function
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function looked like: a 79-instruction N64 leaf that fills two parallel word arrays (an index array, then a key
array 0x20 bytes after it) and exchange-sorts both by key, ascending in one display mode and descending otherwise. The key is a
word from a table in that mode, otherwise a signed byte from 0x18-byte records (`mode * 0xC0 + i * 0x18 + 0x50`). The
project's default profile; no compiler change.

The source change and measurements (the app's judge, `fast_judge` and `compile_and_diff`): the saved m2c best was 2350. A
clean rewrite from the target scored 4545. The steps below took it to 0, each measured from the state before it:
- The two arrays as one record (`struct { s32 idx[8]; u32 key[8]; }`): 4545 -> 3505. The target addresses the key array as
  the index array's base + 0x20 (`addiu $a0, $v0, 0x20`; `addiu $t6, $t8, -0x20` before loop 2).
- Loop 2's test and swap written in each arm of the mode test, `if (G == 3) { if (k[j] < k[i]) { SWAP } } else { if (k[j] >
  k[i]) { SWAP } }`, not one flag and one swap after the join: 1905 -> 1470. jump2 cross-jumps the identical `beqz` + swap
  tails into the single copy the target shows, reorg puts the first arm's `sltu` in its `j` slot, and each arm loads both keys
  itself (`lw $a2; lw $v0` twice). Written once after the join, `&idx[j]` is a loop giv that loop.c reduces to a pointer of its
  own (`addiu $a2, $a2, 4`); in the target it stays `addu $v0, $t0, $t6` in the `beqz` slot. No spelling of a single swap (a
  `j * 4` local, `s32 *pj = &idx[j]`, a byte offset stepped by 4) stopped the reduction. decomp-repair
  `flag_test_body_into_arms` (from m2c's flag form, 890 -> 0).
- The two swaps interleaved: `t = idx[j]; kj = key[j]; idx[j] = idx[i]; key[j] = key[i]; idx[i] = t; key[i] = kj;` (1470 ->
  720). Written one after the other, `key[j]` is loaded again after the stores to the same record. Interleaved, cse reuses the
  comparison's load (`sw $a2, 0($a3)` with no `lw`). decomp-repair `paired_swap_interleave` (495 -> 0 one step before the
  match).
- The descending arm's comparison as `k[j] > k[i]`, not `k[i] < k[j]`: the target loads `k[j]` first in both arms (720 -> 710).
- Loop 1: the table pointer (`lw gLookupTableA`) is reloaded in each arm, but the mode is hoisted. A store through an array
  subscript (`D.key[i] = ..`, `kp[i] = ..`, `*(kp + i)`) is MEM_IN_STRUCT_P with a varying address, which GCC 2.7.2's
  `true_dependence` never lets alias a scalar global, so loop.c hoists the table pointer (2460 to 1965). A plain dereference
  `*kp` may alias any scalar global, so the table pointer stays in the arms. The store is `kp = &D.key[i]; *kp = ..;` (still a
  giv, so the two pointers' preheader copies `move $a2, $v0` / `addiu $a0, $v0, 0x20` come out in the target's order), with
  `idx[i] = i` as a subscript (its `i * 4` is shared by cse with the word arm, so `sll $v1, $t2, 2` fills the `bne` slot). The
  same aliasing reloads the mode unless it is a local read before the loop (`mode = gDisplayMode;`). Loop 2's stores are all
  subscripts, so it reads the global itself and the target hoists that read there (`lh $t7` before loop 2). Without the local:
  1315. No library family copies a global into a local for one loop (repair list 1797938811-5cdd).
- The byte table read as `(gLookupTableA + (mode * 0xC0 + i * 0x18))[0x50]` (495 -> 0). `pointer_int_sum` moves a constant
  term of the index ahead of the rest (`p + (a + c)` becomes `(p + c) + a`), which puts the offset first in the `addu`.
  Grouped, `mode * 0xC0 + i * 0x18` is one giv (`addiu $a1, $a1, 0x18`) and the table comes first. Ungrouped
  (`*(tbl + m + i * 0x18 + 0x50)`) it was 300; the library's `reassociate` and `temporary_hoist_pair` reach 0 from there.

Failed experiments: stepped user pointers `*ip = i; ip++` for the index array (the `sw` then fills the `bne` slot, 695); a
user offset local stepped by 0x18 (665, the increments in the wrong order); `s32 mode` (495 -> 290 from the user-offset state, and no further); the cast
store `*(u32 *)((u8 *)kp + i * 4)` (930, the giv inits in reverse order).

What is controlled evidence and what is one function: each step above is one function, measured in the app's judge from the
state before it; the final source is byte-identical in the app. The MEM_IN_STRUCT_P aliasing rule (expr.c sets it for
subscripts and `*(p + i)`, `true_dependence` exempts such a store from aliasing a fixed scalar) and pointer_int_sum's
reassociation (c-typeck.c) are hypotheses from memory of GCC 2.7.2's source, not re-read for this entry. They agree with every
measurement above and with `passes.py`'s loop notes ("giv at 208 combined with giv at 229 ... reduced to (reg 170)"). The idea that the swap was written once per arm in the original is a
hypothesis that fits every row.
