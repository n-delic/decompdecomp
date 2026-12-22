---
title: KMC GCC 2.7.2 colour lookup as a row pointer, the byte staged past the arm's flag store
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

An N64 racing game's 214-instruction colour-index update (KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`). It is a five-arm
`switch` on a record index. Each arm sets a flag byte of the record (`p[0x410] = 1`) and looks up a colour,
`gColorIndex = T[row * 33 + col]`, where the row and column are signed bytes of the record. When the row is 0 it fills
three bytes with `randomUpTo(3)`. Every arm ends with one cross-jumped `markSaveRange` call, and an 8-pass loop after
the `switch` clears two bytes of 0x18-byte slots and passes `&ptr`. The target:
- builds the table address with `lui; addiu` and adds the row and column to it;
- stores the flag between the table's `lbu` and the global's `sb`;
- in the last loop, stores the slot pointer to the stack, writes the first byte through `$s0` and the second through
  the pointer reloaded from the stack (`&ptr` is taken).

The source change, and the measured result before and after (scores, the judge used):

- A clean byte-pointer rewrite of m2c's draft (`s8 *arg0`, `for` loops, `(arg0 + i)[0x405]`): 4010 -> 3450.
- The row as a pointer local, as in the matched neighbour that reads the same tables:
  `{ u8 *p = &T[arg0[0x412] * 33]; ... p[arg0[0x411]]; }`. The inline sum folds T into the load's `%lo`. Together
  with the loop below: 3450 -> 1065.
- The loop: `ptr = arg0 + (arg1 * 0xC0 + 0x3C) + i * 0x18;` set at the top of each pass, both byte stores through
  `ptr`, `markSaveRange((s32) &ptr, 0x18)`. loop.c reduces the address into `$s0`, and because a byte store may
  alias the stack slot, the second store reloads `ptr`.
- The flag store after the colour statement: 1065 -> 1025.
- The colour read into a `u8` local, then the flag store, then the global store: 1025 -> 0. A char store and the
  table load may alias, so the scheduler keeps the source order. The target's load comes first, and the store to the
  global comes last.

Failed experiments that would otherwise be repeated:

- The lookup written inline, `c = (&T[r * 33])[col]`, with the staging: 1825.
- `arg0[i + 0x405]` for `(arg0 + i)[0x405]`: 20.
- The loop pointer with `0x3C` outside the product's parentheses (`arg0 + ((arg1 * 8 + i) * 0x18 + 0x3C)`): 1720.
- `sp = cur = BASE + i * 0x18` keeping m2c's cursor, with the counter's step left mid-body: no change; the step must
  go to the end of the body.

What is controlled evidence and what is one function:

One function, exact judge (the app's `compile_and_diff`: matched). On the m2c lineage, starting from the saved best,
each edit was measured alone:
- row pointer: 4010 -> 2535;
- staging: 3750;
- both: 1915;
- with the loop: 1700.

decomp-repair #4474 adds the rules: `row_lookup_flag_store_staged`, a guarded-loop site in `counter_slot_pointer`,
and `fenced_counter_step_below_store`. With them the library chain reaches 0 from the saved best:
4010 -> 1915 -> 1700 -> 1140 -> 480 (`case_temporary_split`) -> 0 (`fence_strip`).
