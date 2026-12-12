---
title: Matrix scaling: a pointer declared after the compiler's address registers wins its priority tie
kind: function
compiler: sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-12
---

What the function (or case) looked like and the exact compiler and flags:

A 947-instruction N64 camera routine (SN64 GCC 2.7.2, `sn-n64-272-0001`, the function's own flags
`-G0 -mips3 -O2 -mgas -meb -mhard-float`, no profile change) that scales four 3x3 `s16` matrices in place, one per
block, each followed by two calls. Its saved best was written with macros (`SCALE`, `ORDINARY_*`, `PRIOR_LATE_*`,
`FOURTH_*`) and pointer locals (`olderMiddle`, `thirdBase`, `fourthRowOrigin`, `priorLate`, `fourthOutput`) declared
at the top of the `if` that holds the four blocks. All the rows left at 100 were three saved registers exchanged
among `$s5`/`$s6`/`$s7`: `fourthRowOrigin` and two compiler-made address registers (the third matrix's column
addresses `sym+0x24` and `sym+0x42`, pseudos 591 and 712) all at global.c priority 344 (6 references over a doubled
live length of 348), so `allocno_compare` broke the tie by allocno number and the declared pointer (pseudo 396) went
first. `alloc_roles.py --whatif` replayed all 127 allocnos exactly.

The source change, and the measured result before and after (scores, the judge used):

The steps, each judged with `fast_judge.py` and confirmed with `setup.py try` (the app's `compile_and_diff`):

1. 210 -> 100 (an earlier session): `thirdBase`, `fourthRowOrigin` and `fourthOutput` were computed from
   `olderMiddle` (`olderMiddle + sizeof(Mtx)`); written from the constant address `olderMiddle` was set to, cse gives
   them REG_EQUIVs and update_equiv_regs doubles their live length (priority halved). Together with staging block 1's
   `m22` store in a temporary so `priorLate = &D[1]` is set before the store (`{ int v; v = E; priorLate = ...; m22 = v; }`).
   Alone: substitution 2140, staging 210; together 100. decomp-repair `constant_pointer_substitute`,
   `store_stage_pointer_first`, and the combined child `constant_pointer_substitute_staged`.
2. 100 -> 10: `fourthRowOrigin` declared in a block opened inside the third matrix's block, just before the statement
   that first assigns it, with the fourth block moved inside (the third block's closing brace moved to the end of the
   `if`). Its pseudo is then numbered after 712, so the tie goes 591, 712, `fourthRowOrigin`: the target's
   `$s5`, `$s6`, `$s7`. decomp-repair `late_declaration_nest`.
3. 10 -> 0: the fourth block's `sx = sx * (m02 * a / 4096) / 4096; ... m02 = sx;` (the last use of the horizontal
   gain) written to a fresh block local, `new02 = sx * ...; ... m02 = new02;`: the product leaves `sx`'s register
   (`$a2`) for the target's `$v0`. decomp-repair `self_update_local_split`.

The matched source keeps the macro scaffolding from earlier sessions only in expanded form (the step-2 nest cannot
be written through the macros, whose arguments sit inside the blocks they would have to cross).

Failed experiments that would otherwise be repeated:

Before step 2 the previous session noted "one more surviving instruction in `fourthRowOrigin`'s life" (priority 342)
as the other way to lose the tie; the declaration order did it without touching the instructions. Step 3 had failed
before step 2 (the earlier session's "whole stage fourth separate gain" exchanged the gain registers); after step 2
it was the last row.

What is controlled evidence and what is one function:

One function. The rule behind step 2 is GCC 2.x's: a block's locals get their pseudos when the block's declarations
are expanded, and `allocno_compare` orders equal priorities by allocno number, so where a variable is declared
decides ties against the compiler's own address temporaries. The library families reproduce each step from the state
before it (tests in decomp-repair `pointer_tie_repairs`).
