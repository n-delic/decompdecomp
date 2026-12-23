---
title: KMC GCC asset glyph blitter, a for loop's own entry test in place of a bound guard and record-element byte reads
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: controlled
date: 2026-12-23
---

A 258-instruction N64 function, `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2`: it picks a pair of asset names by a
record's flag and a parameter, finds both assets (`findAssetByName(name, &idx, g, g, 1)`, `->0x18`), copies two
0x800-byte blocks into them (the target's `or; andi 3; beqz` then `lwl/lwr` or `lw` loops, GCC's block move of a
byte-aligned record), then blits 13x22 glyphs from a language table for each character of a string. A matched
neighbour (the loader that fills the same blocks) was a twin: its `typedef struct { u8 b[0x800]; } Blk800;` and
`*(Blk800 *) dst = G;` gave the copies at once.

Judged with the app's judge (`fast_judge.py`, then `compile_and_diff`):

- m2c's draft, the saved best: 12386. A typed rewrite from the target and the twin: 5521.
- The record byte read for each call (`lui $a2; addu $a2, $a2, $s0; lb $a2, %lo(D)($a2)`, only `arg0 * 0x74` kept in
  `$s0` across the call): `D[arg0 * 0x74]` on a `char` array 2565, an `off` local with `*(s8 *)(D + off)` 5810, a
  0x74-byte record element `D[arg0].b` (or `s8 D[][0x74]; D[arg0][0]`) 1345. Every arm first: `arg0 >= 0` before the
  `else` that tests nothing.
- `if (x >= 0 && n > 0) { for (i = 0; i < n; i++, x += 13) { .. } }`: KMC folds the `&&` into a branchless
  `nor; srl; slt; and; beqz`; the target has `bltz` and then `blez n`, the `for`'s own copied entry test. `if (x >= 0) {
  for .. }` 750 from 1345; `if (x >= 0) if (n > 0)` and `if (x < 0) return;` 200 (a second `blez`).
- The two glyph stores' index: `dst[0x280 + row * 64 + x + col]` 750, `dst[row * 64 + col + x + 0x280]` (or
  `(dst + 0x280)[row * 64 + col + x]`) 0 with the guard fix; `(row + 10) * 64` 740-755.

The library from 1345: `commuted_operand_declaration_swap` 605, decomp-repair rule `for_entry_bound_guard_drop` 5
(new, #4783), `commuted_factor_sites` 0. Without the rule prove_chain took `nested_guard` (205) and stopped at 5 on a
scaffold zero local. From m2c's draft the library reaches 8621 (`word_block_copy`, `m2c_block_move_source_first_struct_copy`,
`nested_guard`); the merged second call after the arms (one shared `jal` that jump2 made, with its fifth argument lost)
written in each arm is on the repair list (1797991724-af9e), and the ladder and record-element edits score 8746 each
until it is.

The scores are controlled (one edit each on the same source, the same judge). That `fold_truthop` makes the branchless
value is read from the output, not from a dump. This is one function.
