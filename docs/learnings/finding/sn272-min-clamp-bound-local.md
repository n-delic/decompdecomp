---
title: SN GCC 2.7.2: a min clamp's bound in an entry local, a nonzero-or-default pick as copy plus guard, and first-member stores that keep the scheduler's order
kind: finding
compiler: SN64 GCC 2.7.2 build 0001 (-G0 -mips3 -O2 -mgas -meb -mhard-float)
evidence: controlled
date: 2026-12-12
---

What the function (or case) looked like and the exact compiler and flags:

A 422-instruction N64 sprite-drawing routine (`sn-n64-272-0001`, `-G0 -mips3 -O2 -mgas -meb -mhard-float`; the KMC
2.7.2 and other SN builds were all further away). For each sprite it either draws one quad, or walks the sprite in
64x64 tiles with two nested `do`/`while` loops, clamping each tile's width and height to 64. Each quad loads a
texture (palette: the sprite's own field, or one computed from the tile when the field is zero), writes two
display-list words and four vertices through a global vertex cursor. Matched (5935 at the start, 0 now).

Spellings that decided large parts of the diff, each measured alone on the same draft:

- **The clamps.** The target loads the bound into the clamped variable and compares two registers
  (`li $s4, 0x40; slt $v0, $t4, $s4; bnel ...; move $s4, $t4`). With the literal (`th = h < 0x40 ? h : 0x40;`, or
  `tw = 0x40; if (w < 0x40) tw = w;`) cse folds it into `slti`. Written as an entry local, `sz = 0x40;` at the top
  and `th = sz; if (h < th) { th = h; }`, the compare is register to register; `sz` never gets a hard register
  (reload rematerialises the `li`), and the loop's allocation moves with it: 4670 -> 4375; on a later draft 3675
  (register compare, literal kept) -> 3150 (entry local). Family `min_bound_constant_local`.
- **The palette pick.** Target: `lh $a2, 6($t6); beqz $a2, L; ...; j J; move $a3, $a2`. The ternary
  `pal = spr->pal ? spr->pal : tile + tex * 16;` compiles to `bnez` with the default on the fall-through path.
  `pal = spr->pal; if (pal == 0) { ... }` for the untiled pick only: 3150 -> 2120 (both picks: 2775). Family
  `nonzero_default_split`. The final match needed the block-temporary spelling in that arm,
  `{ s32 p = spr->pal; if (p != 0) { pal = p; } else { pal = ...; } }` (the extra pseudo reorders the allocation,
  so it only paid once the rest was right: 500 -> 0 as the last step); the tile-loop pick stays a ternary. Family
  `nonzero_default_block_temp`.
- **The `+ 0x10` half-texel offset** written through an entry local `half = 0x10;` (`s0 += half;`): 2090 -> 1475.
  The app's `shared_store_constant` proposes exactly this (as `__repair_constant`).
- **The vertex `x` stores.** GCC 2.7.2's scheduler (`true_dependence`, `anti_dependence`, `output_dependence` in
  sched.c) lets a store that is "in struct" (a member access, or an address computed by addition) through a varying
  pointer pass any access to a scalar global. The vertex cursor is a global; with `D->x = X;` its updates sank
  below the next vertex's stores. Written `*(s16 *)D = X;` (not in struct), each update stays right after its
  vertex's `x` store as in the target: 1475 -> 695. Family `first_member_plain_store`.
- **The item address** `i * sizeof(Item) + (u32)base` with `base = D_801E1E28` in a local: the target adds the
  scaled index first (`addu $a0, $v1, $v0`): 695 -> 665. `&D_801E1E28[i]` and `D_801E1E28 + i` let loop
  strength-reduce `i * 20` (10010, 4141); as the last step 1323 -> 0. Family `element_byte_address_sum`.
- **Untiled order.** `s0 += half; s1 += half;` before `dx = w * sx / 0x1000;` (the signed divisions open new basic
  blocks, and the target has the adds in the block of the first division), and the vertices from `py` rather than its
  copy `cy` (2.7.2 does not propagate the copy into the arm that never changes it; 960 -> 0 as the last step,
  family `arm_copy_source_reads`): the last 640 -> 40 -> 0 steps, together with the pre-loop order (`fullW = w;` first) and `tile` shared
  by both arms (`sibling_block_locals` already offers that, 700 -> 0; `store_run_move` moves the adds, 2320 -> 265
  -> 0).

Failed experiments that would otherwise be repeated:

- An `if`/`else` palette pick without a temporary is the same as the ternary.
- Writing the display-list words through `u32 *` instead of struct fields changes which stores the `D_8009BBD4`
  count load may pass, but every mix also made cse reload the display-list pointer (2220 at best, from 2100); the
  prologue matched anyway once the rest was right.
- The count as a struct member (`D_8009BBD4.n`): 3210.
- `tile = (v & 0xC0) / 16; tile += (u & 0xC0) / 64;` fixed the untiled schedule at one point (1005 -> 640) but ties
  the first division's temporary to `tile`'s register (`$a1` instead of the target's `$v0`); the single expression
  is right once the arm's other statements are in the target's order.

What is controlled evidence and what is one function:

Each score step above is controlled (one change, same draft, the app's judge; `fast_judge` agreed). The
`MEM_IN_STRUCT_P` rule is read from the compiler's sched.c and expr.c (`INDIRECT_REF` without an addition is not in
struct). That other functions of this compiler want the same spellings is one function's evidence.
