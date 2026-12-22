---
title: A recursive entry builder: a call result narrowed by a cast, a child address set before the argument's fix-up, a float argument computed before the array stores (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 242-instruction N64 recursive tree walker. KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`, the function's own profile,
which I didn't change. It takes an entry from a pool and compares a node's name with five strings. Then it opens a slot
(`createSlotAndNotify`), or fills two float vectors from the node's bytes and calls a setup function, or opens a system
slot. Last it recurses into the node's child (`node->child`, 0x24-byte records) and then into its sibling. The saved best
was the m2c draft with one search scaffold, a `__typeof__(..) callArg` block. Its rows were the `sll; sra` missing after
`createSlotAndNotify`, an annulled `bltzl` where the target has `bgez`, and a float load in the wrong order.

The source change, and the measured result before and after (scores, the judge used):

Scores are from the app's judge-worker (`fast_judge.py`), confirmed with `compile_and_diff`: 1005 -> 440 -> 330 -> 5 -> 0.
All five edits were needed. Leaving one out gave 300 / 400 / 65 / 325 / 5:

1. `var_s3 = (s16) createSlotAndNotify(...);`. The target sign-extends `$v0` (`sll 16; sra 16` straight into `$s3`).
   The callee's matched C returns `s32` and the local stays `int`, because the other reads of the local show no
   extension. Alone 845. This is decomp-repair rule `call_result_narrow_cast`.
2. `temp = arg0 + (node->child * 0x24); if (a2 < 0) { a2 = arg2; } f(arg0, temp, a2, ...)`. In the m2c draft, `temp` held
   only the index and the sum was written inside the call. With the address set first, reorg puts the `addu` in the
   delay slot of `bgez` and the fix-up stays a plain branch over one move. Alone 600. This is rule
   `index_local_address_before_fixup`.
3. `e->slot = t; var_s3 = t;` after the `allocSystemSlot` call: the store comes before the copy. Alone 1035, as the last
   step 65 -> 0. The library's `statement_slide` already finds it.
4. The `setConeAxis` float argument (the byte at 0x1C over a double constant) is computed into a local before the three
   `sp28[i]` stores. The target loads `0x1C` straight after the first element's `div.d`. A grid over the four statement
   orders found it (330 -> 5). Alone 680. This is rule `call_float_argument_before_array_stores`.
5. The sibling's index goes in the other `s32` local, not in m2c's reused `var_s3`. Otherwise cse tests `var_s3` in the
   `bgez` where the target tests the copy in `$a2`. 5 -> 0, and `split_integer_phase` already finds it.

Failed experiments that would otherwise be repeated:

- Declaring `var_s3` as `s16` (instead of casting the call) gives an extension at every read of it. The tail then
  extends `$s3` again before the `bltzl`.
- In the tail, assigning `var_a2` inside the `if`, or writing the fix-up as `?:` or as `if/else`, changed nothing or
  made it worse (15 to 1235) until the sibling's index was moved out of `var_s3`.

What is controlled evidence and what is one function:

All of this is one function. The five leave-one-out scores and the rules' children (each judged 0 from the state before
its edit) are measured. The reasons I give for edits 2 and 5 (reorg's delay-slot fill, cse choosing the older register
of an equivalence) are hypotheses that I didn't check in the compiler source.
