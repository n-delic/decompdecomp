---
title: IDO -g3 -O1 near-misses: same-line pushes, base-first index spellings, one-case switches and p += n
kind: finding
compiler: ido-5.3 -g3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-21
families: [ido_same_line_block_collapse, same_line_store_reverse, ido_scaled_word_subscripts, sum_constant_before_scaled_index, one_case_switch_if, word_bit_test_byte_read, address_of_index_step_compound, byte_sum_field_member_index, signed_byte_field_copy_read]
---

What the function (or case) looked like and the exact compiler and flags:

The ten nearest misses (30 to 295) of a sweep over the 150-399 instruction functions of an N64 racing game, every one at
the profile above (one at `ido-7.1` with the same flags). The sweep's automatic lift had left them with register rows,
`lui` order or a single opcode. All ten were closed by hand in one session; nine are recorded as matched, the tenth is exact
by its instructions and waits for a reimport of an overlay the app places at the wrong address (its jump table reads wrong).

The source change, and the measured result before and after (fast_judge, then the app's `compiler_experiments` trial):

- A sound routine's trace pushes (`ring[i] = s; if (++i >= 0x400) i = 0;`), the `lui` of the second push in the wrong order
  after four record stores: each push's store and wrap test on one source line, as the game's macro wrote them: 30 -> 0.
  The existing `ido_same_line_block_collapse` gives it; the sweep's lift never ran it.
- A list unlink with two stores m2c put on separate lines: one line (`same_line_store_reverse`, existing): 60 -> 0.
- Two word reads by m2c's byte sums, `*(f32 *)(SYM + (i * 4))` and `M2C_FIELD((P + (i * 4)), u8 **, 0xC)` on a global
  holding a pointer: as subscripts, `((f32 *) SYM)[i]` and `((u8 **)((s8 *)(P) + 0xC))[i]`, the base loaded before the
  index is scaled. Each alone worse (370, 345), both 0 (from 90). Rule `ido_scaled_word_subscripts`. Also: an `extern f64`
  pool constant made a literal (22050.0) was worse here (240); keep the extern unless the target shows store forwarding.
- Two camera setters (twins): `sp48 = 0.0f; sp44 = 1.0f;` on one line (`same_line_store_reverse`, 105 -> 85 and
  165 -> 145), then m2c's `P + (i << 5) + 0x4B0` (a row of an array at 0x4B0 of what P points at) written
  `P + 0x4B0 + (i << 5)`: 85 -> 0 and 145 -> 0. Rule `sum_constant_before_scaled_index`. `(i << 5) + P + K`,
  `P + i * 0x20 + K` and `P + ((i << 5) + K)` all stayed at 85.
- A menu handler: m2c's one-case `switch (x) { case 0x63: x = 4; break; }` as `if (x == 0x63) { x = 4; }`. After the
  `switch` ugen reloaded the record pointer for the store; after the `if` it reuses the register of the test: 205 -> 0.
  Rule `one_case_switch_if` (`switch_if_chain` takes two or three cases only).
- A table builder: m2c's byte test `((u32) ((s32) M2C_FIELD(p, u8 *, 0) * 2) >> 0x1F)` where the target loads the word
  (`lw; sll 1; srl 31`, a one-bit field) as a word read (or a `u32 :1` bit-field member): 295 -> 95, rule
  `word_bit_test_byte_read`; then both cursor steps `p = &p[n];` as `p += n;`: 95 -> 0 (one alone 20 or 85), rule
  `address_of_index_step_compound`. The element address costs one more temporary than the sum, and IDO -O1's round-robin
  temporaries shift every later register by one.
- Two menu handlers (308 and 380 instructions) with 7 and 14 reads `M2C_FIELD((p + p->idx), s8 *, K)`, `addu` operands
  swapped in each: the reads as array elements of a member, `p->tbl[row][p->idx]` (`s8 tbl[7][20]` at 0xDA7; K steps by
  20) or, for a rule, `((struct { u8 pad[K]; s8 a[1]; } *)(p))->a[idx]`: 35 -> 0 and 70 -> 0. Rule
  `byte_sum_field_member_index`; every single-site child is 30, so all sites go in one child.
- A menu handler at `ido-7.1`: m2c typed a byte field u8 from an unsigned `switch` on it, but its copy to a signed field
  loads it signed (`lb` then `sb`): the copy's read as `s8`: 200 -> 1, the 1 being the jump table of an overlay the app
  maps wrongly (its entries checked by hand against the ROM). Rule `signed_byte_field_copy_read`.

Failed experiments that would otherwise be repeated:

- For the `addu` operand swaps of `p + p->idx`: `(idx + p)`, `((s8 *)p + K)[idx]`, `p[idx + K]` and `p[K + idx]`: all 35.
  Only an array member (a struct field, or `(s8 (*)[N])` cast) puts the base first.
- `prove_chain --families all` stopped at its 400-child cap on five of these without an improving child; naming the
  same-line families (`--families same_line_store_reverse,ido_same_line_block_collapse,...`) found the first steps at once.

What is controlled evidence and what is one function:

Each result is one function (two twins for the sum order, two for the member index), judged in the isolated judge and
then by an exact `compiler_experiments` trial applied to that function alone. The rules were each checked on the C
before the fix (child = the fix, same score) and on C without the shape (no child); nothing was compiled.
