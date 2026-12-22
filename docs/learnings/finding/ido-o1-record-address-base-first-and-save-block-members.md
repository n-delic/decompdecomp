---
title: IDO 5.3 -O1: a record's address and a byte member array want the subscript (base first); a save block's constant-index array members want scalar members
kind: finding
compiler: ido-5.3 -g3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: controlled
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

Seven functions of an N64 racing game's menu overlay, each sitting on the game's default ido-7.1 -O2 -mips2 profile
and exact only under ido-5.3 `-g3 -O1 -mips1` (struct copies through `$at`, a `nop` after every load, statements in
source order, so -g3; plain -O1 keeps the scheduler: a 823-instruction save routine was 2580 under -O1 and 0 under
-g3 -O1). Each match was applied as a per-function `compiler_experiments` trial plus `suggest`.

1. An 880-instruction menu input handler passes the selected 0x6C-byte object to a draw call,
   `func(m + i * 0x6C)` with `m` a `u8 *` menu record. The target adds base first, `addu $a0, $t2, $t5` (`$t2` the
   record, `$t5` the scaled index). `&((T *)m)[i]`, `(T *)m + i`, `(T *)(m + i * 0x6C)`, `(u32)m + ...`, and a typed
   `T *m` all give `addu $a0, $t5, $t2`: IDO -O1 adds a written sum, and the address of an element, in the order it
   evaluates it, the product first. A subscript whose value is the row decays base first:
   `((u8 (*)[0x6C])m)[i]` (or `((T *)m)[i].first_array_member`). 810 -> 35.
2. The same function toggles a byte of a table inside the record, `*(s8 *)(m + 0xDA7 + i) ^= 1`: target
   `addu $t3, $t4, $t7; lb $t5, 0xda7($t3)` (record first). Byte arithmetic gives the index first; the record's member
   array, `((struct { char pad[0xDA7]; s8 a[1]; } *)m)->a[i]`, gives the base first. 35 -> 0.
3. An 823-instruction save routine copies globals into a 0x2CC0-byte save block. Fourteen s16 header fields declared
   as `s16 rep[14]` and written `blk.rep[3] = D_...` compiled as `lui; addiu $t9, %lo(blk); sh 0x486($t9)`; the target
   has `lui $at, %hi(blk+0x486); sh %lo(blk+0x486)($at)`, which fourteen scalar members (`s16 r486;`) give.
   14915 -> 2580 (then -g3: 0). A constant subscript of an array member keeps the array's base address in a register;
   a scalar member folds into the access.
   The block's other members (`blk.m328[i]`, whose target relocation names a local label `.L8015B850` inside another
   function's range and shows as a raw `lui 0x8016` / `sb -0x47b0($at)`) needed nothing: the judge resolves the
   address, and the plain member matched once the header was scalar.

The source change, and the measured result before and after (scores, the judge used):

Measured with the app's fast_judge (the exact link judge) under the flags above; the app recorded each function
as matched with score 0 after `suggest`. Cases 1 and 2 are controlled: undoing either alone in the exact source
brings back only the `addu` operand order and the registers that follow from it (800 and 35).

Failed experiments that would otherwise be repeated:

- `&(&((T *)m)[0])[i]` (register_base_subscript_decay's form) stays product first here (800): the decay trick works for
  a subscript that is read, not for the address of an element.
- Swapping operand order in the C (`i * 0x6C + m`) or casting the pointer to an integer changes nothing: IDO
  reorders the sum itself.

What is controlled evidence and what is one function:

Cases 1 and 2 are controlled on one function. Case 1 is now the decomp-repair rule
`byte_row_product_subscript_base_first` (RetroReversing/decomp-repair#4428); case 2 is the 1-byte widening of
`base_offset_member_index`, on the repair list as 1797953068-e1fa. Case 3 is one function.
