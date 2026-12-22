---
title: IDO -O2 material state writer, display-list packets in the arms of ifs, written from the SDK macros or repaired from m2c's draft
kind: function
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 648-instruction N64 function that fills a 96-byte render state from a material's flags (geometry mode, filter, primitive colour, render and
cycle mode), writes a packet for each part that differs from the state last sent, copies the state onto that one and returns the display-list
cursor. The project's default is `-O1 -mips1`, where 51 attempts left a stub (64600). The target has `bnel`/`beql`, filled slots and no `nop`
after its loads: `-O2 -mips2`. Its material is a packed record: `lwl/lwr` for a flag word, `lwl/lwr; mtc1` for four floats.

The source change, and the measured result (fast_judge, all under the profile above). Written by hand from the target, one macro a packet:

| source | score |
| :-- | --: |
| typed records, `gfx++` packets on one line, `*(__unaligned f32 *) &m->r` for the packed reads, m2c's folded words | 2052 |
| every packet word in `_SHIFTL` form (its masks), and `mode` stored before `cycle` in three arms | 27 |
| the three whole-word comparisons turned round (`old.x != cur.x`) | 2 |
| `level`, `format` and the fog range declared in the blocks that use them (the frame) | 0 |

From m2c's draft, with the library's rules and families:

| step (decomp-repair) | score |
| :-- | --: |
| draft | 54655 |
| `m2c_aligned_memcpy_record_copy` | 50635 |
| `m2c_packet_arms_param_cursor`: 17 packets through copies of the parameter, all on the parameter | 21150 |
| `m2c_unaligned_field_reads`: `M2C_UNALIGNED32(..)` as `__unaligned` reads | 11030 |
| `m2c_shared_store_goto_arms`: `v = K; goto block_N;` as the store in each arm | 10125 |
| `folded_zero_or_constant`: `G = 1` as `G \|= 1` | 9625 |
| `scaled_difference_numerator_factored` | 8780 |
| `m2c_field_record_view`, `gbi_packet_macro_words`, `merge_disjoint_temporaries`, `commute_factor` | 1905 |
| `gbi_texture_and_fog_words`: gSPTexture's and gSPFogPosition's masks, a `u16` level | 1200 |
| `m2c_stepped_field_temp_reread` | 1145 |
| `m2c_stored_channels_compared`: the stored colour bytes read back in the comparison | 40 |
| `m2c_previous_state_same_record` | 0 |

Failed experiments that would otherwise be repeated:

- `#pragma pack(1)` for the material: the app refuses pragmas. `__unaligned` in the cast is enough.
- Separate locals for the fog's four channels and the primitive colour's (they looked like the missing 16 bytes of frame): 85. One set of
  `r, g, b, a` is right; the frame is the block-scoped locals.
- The colour bytes read back alone, while the twice-stepped geometry word still has its temporary, are worse (1200 -> 1565); with the
  temporary gone they are 1145 -> 40.
- The second state global declared as the same record without turning the comparisons round: 40 -> 65; both 0.
- `prove_chain.py --families all` from the draft, before these rules: it takes `field_store_pair_volatile_pin` first (41035) and stood at 33300
  after 700 judged variants.

What is controlled evidence and what is one function:

Each row is one edit on the row above, all on one function. `ori $t, $zero, K` for `G |= K` after `G = 0` and the `addiu` for a plain `G = K` are
measured on this compiler; that uopt folds the zero and keeps the operation is a hypothesis.

The permuter: decomp-repair #4605 adds the eight rules named above that the library did not have. None needs an engine change.
