---
title: IDO -O2, a sound bank's relocator: one load of a tested field with a skipped temporary, four counted-down loops on one counter
kind: function
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-22
---

A 171-instruction function that adds a base address to four pointer fields of a bank header (each tested first), then walks four
tables with a count each: 8-byte entries (one pointer), a call per 0x10-byte entry, 0x18-byte entries (a pointer relocated under a
test) and 0xC-byte entries (two pointers and a cleared word). Its profile was `-O1` and its saved best a stub (16237 after 89
attempts); `beql`, `bnel`, filled slots and `andi 0x3; negu` say `-O2 -mips2`.

Written from the target with typed records under that profile it was 490 at the first compile, then (isolated judge; the app recorded 0
through `suggest`):

1. Every field tested as a pointer and summed as a word, `if (*(u8 **) &h->f != 0) { h->f = h->f + base; }`: 490 -> 60, every register
   row. Only the first field shows two loads (`lw $t6; beql $t6; ..; lw $t7`); the others show one, `lw $t9; beqz $t9; addu $t1, $t9,
   $s1`. The skipped number (`$t0`) is the second load that was dropped after registers were numbered. A plain `s32` test puts the
   value in `$v0` instead.
2. The call loop's pointer step in the `for` header after the counter, `for (n = h->count; n != 0; n--, p++) { f(p, base); }`: 60 -> 0
   (the parameter's reload and the pointer's step change places). `p++;` as the body's statement is 60, `f(p++, base)` is 60 too.

From m2c's draft (18474) the library now gets to 0 by itself in eight steps: `ido_countdown_remainder_unrolled_for` 3838,
`stepped_cursor_temp_store_before_step` 1698, `m2c_relocated_pointer_fields_word_sum` 718, `field_update_before_sibling_store` 238,
`guarded_countdown_steps_for` 39, `disjoint_local_merge` 4, `m2c_spill_home_names` 2, `disjoint_local_merge` 0. The last three are m2c's
`var_v1`, `var_v1_2`, .. as the one counter they were (it alone gives `$v1` in the call loop) and the unread locals' frame homes.

Worth knowing about the draft:
- `M2C_FIELD(p, M2C_UNK **, 0x10) + arg1` adds to an `s32 *`, so C scales it by four: wrong code, not a near-match.
- m2c lists two updates of one record in the order of the target's stores, which as1 turned round; the source order is that of the loads.

Failed: ido-7.1 with the same flags scored the first version the same 490, so the compiler version was not the difference.

decomp-repair #4511. One function; that as1 is the pass that drops the second load is a hypothesis, read from the numbering.
