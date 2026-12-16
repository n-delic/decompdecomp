---
title: IDO adds a member array's base before the scaled index; a byte sum adds the product first
kind: finding
compiler: ido-5.3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: controlled
date: 2026-12-16
families: base_offset_record_address
---

## What the function looked like and the exact compiler and flags

A 94-instruction setup routine in an N64 puzzle game (`ido-5.3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm
-Wab,-r4300_mul`, the function's own profile, unchanged). It initialises two 0x78-byte player records at offsets 4
and 0x7C of a `u8 *` state parameter, then walks a newline-separated string and, for each line, calls a helper with
the address of one of those records, chosen by a byte table indexed by a stack counter. m2c (and the saved best, 65)
wrote that argument as a byte sum:

```c
func_8007FEF4(var_s1, var_s0, arg0 + (D_800D3200[sp2C] * 0x78) + 4);
```

Every instruction was right; thirteen register rows remained. The target loads the table index first into `$t5`,
then the base into `$t4`, and adds `addu $a2, $t4(base), $t7(product)`; ours used `$t4` for the index, `$t7` for the
base and added `addu $a2, $t6(product), $t7(base)`. The epilogue's four stores, after the loop, used temporaries one
register round apart (`$t5`/`$t6` against `$t4`/`$t5`), all from the same difference.

## The source change, and the measured result before and after

The argument is the address of an element of a structure's array member (`&state->players[order[n]]`). Written so,
with a record type for the state, the function is exact (fast_judge 65 -> 0, then `compile_and_diff`):

```c
typedef struct { u8 b[0x78]; } R78;
typedef struct { s32 m0; R78 m4[2]; } S0;
func_8007FEF4(var_s1, var_s0, (u8 *)&((S0 *)arg0)->m4[D_800D3200[sp2C]]);
```

IDO evaluates an ARRAY_REF of a member as `(base + member offset) + index * size`, with the base as the first
operand of the `addu` and loaded first (so it takes the earlier temporary), and folds the member offset into a
trailing `addiu`. A plain byte sum, in any association, evaluates the product first.

## Failed experiments that would otherwise be repeated

All 65, the same thirteen rows: `((u8 *)arg0) + (D[i] * 0x78) + 4`, `(arg0 + 4) + (D[i] * 0x78)`,
`&arg0[D[i] * 0x78 + 4]`, a record array through a cast pointer `(u8 *)&((R78 *)(arg0 + 4))[D[i]]`, and
`(u8 *)(&((R78 *)arg0)[D[i]]) + 4`. Only a member array changes the order: the same rule as
`base_offset_member_index` found for loads on agbcc (a cast element pointer stays pointer arithmetic).

## What is controlled evidence and what is one function

The six spellings above were judged on the same function with the same profile, one change each (controlled). That
this is IDO's general evaluation order for member ARRAY_REFs rests on this function and the grid filler in
`ido-grid-filler-byte-sums-as-row-arrays.md` (two-dimensional, the same base-first order). decomp-repair
`base_offset_record_address` writes a byte-sum address that is not read through (a call argument, an assignment's
value, a parenthesised operand) as the element of a member array, `(T)&((struct { char pad[K]; struct { char b[N]; }
a[1]; } *)(base))->a[i]`.
