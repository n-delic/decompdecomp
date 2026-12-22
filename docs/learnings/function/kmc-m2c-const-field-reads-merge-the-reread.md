---
title: m2c's const field reads let cse merge the target's second lh: the setter twins from their m2c draft (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: controlled
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

Two more of the 38-instruction N64 setters of kmc-field-index-reread-after-pointer-store.md (an object's clamped
`s16` index at 0x50, two callbacks at 0x58 and 0x5C, a halfword and a byte table looked up by the index and stored at
0x62, 0x52 and 0x64), KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`. Their saved bests were still m2c's draft (165):

```c
M2C_FIELD(temp_v0, M2C_UNK **, 0x58) = &startSurfaceSound;
M2C_FIELD(temp_v0, M2C_UNK **, 0x5C) = &tick;
temp_v1 = *(u16 *)(HALF + (M2C_FIELD(temp_v0, const s16 *, 0x50) * 2));
M2C_FIELD(temp_v0, s16 *, 0x64) = (s16) (s8) BYTE[M2C_FIELD(temp_v0, const s16 *, 0x50)];
M2C_FIELD(temp_v0, u16 *, 0x52) = temp_v1;
M2C_FIELD(temp_v0, u16 *, 0x62) = temp_v1;
```

The target loads the field twice (`lh $v1, 0x50($a1); lh $a0, 0x50($a1)`) and stores 0x62, 0x52, then the byte; ours
one `lh`, and every register after it shifted. `field_index_reread_split` never fires on this spelling (its sites read
`*(s16 *)(p + K)`), and the earlier finding's fix alone (the index local) does nothing here.

The reason is m2c's `const`: GCC 2.7.2's cse never marks a MEM with `RTX_UNCHANGING_P` as in memory (cse.c
`canon_hash` sets `hash_arg_in_memory` only for a MEM without it; `elt->in_memory = ... && ! RTX_UNCHANGING_P`), so no
store invalidates a read through a `const` pointer and the second read is merged into the first whatever stores lie
between. (That a `const T *` read carries `RTX_UNCHANGING_P` is read off the result, not traced through expr.c.)

The source change, and the measured result before and after (scores, the judge used):

The app's standalone judge (`fast_judge.py`), on the m2c draft:

| source | score |
| --- | --- |
| m2c draft | 165 |
| `const` dropped from the two field reads | 165 |
| `int i = field;` above the callback stores, used for the halfword table | 165 |
| byte value in an `s8` local, stores 0x62, 0x52, 0x64 | 155 |
| index local and `const` dropped | 20 (only the 0x64 store early) |
| index local, `const` dropped, stores 0x52, 0x62, 0x64 | 20 |
| index local, `const` dropped, byte store inline but moved last | 1455 (the field is read after the u16 stores) |
| index local read just before its use, not above the callback stores | 155 |
| all three: local above the stores, no `const`, byte local, stores 0x62, 0x52, 0x64 | **0** |

The app recorded `func_800B828C` matched (165 -> 0) with the matched twin's C written for its tables and callback.
decomp-repair `m2c_const_field_index_reread` (rules/m2c_const_field_index_reread.json, PR #4094) writes the three edits
as one child, guarded by the target's two loads and its store order: from the m2c draft, 0 on this function and 0 on
its open twin `func_800B8594`; no child on the plain-cast sources or without the target listing.

Failed experiments that would otherwise be repeated:

- The pinned library (0.6.716, `prove_chain.py --families all`, 400 of 642 children judged) and the current library's
  `propose` (70 children, all judged): nothing below 165.

What is controlled evidence and what is one function:

The cse rule is read from GCC 2.7.2's cse.c and agrees with every row (with `const` the reads merge across any store;
without it they stay two loads only when the local is read above the stores). The store order and the byte local were
measured on two functions with the same code.
