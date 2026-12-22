---
title: an IDO -O1 panel drawer, text positions in u16 registers stepped between the calls and signed byte registers
kind: function
compiler: ido-5.3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
---

What the function looked like: a 315-instruction N64 panel drawer (icons, a formatted count, a centred name, two button
prompts), saved best 8630. Its locals were m2c's words, and every text position was written out inside the draw call.

A typed rewrite from the target's assembly (a record for the panel, register locals in `$s0..$s7` order) judged 34 at
the first compile, all of it from two things:

| edit | score |
|---|---|
| the rewrite, `x += w; y += 1;` on one line, the word local directly below the buffer | 34 |
| the two steps on separate source lines (on one line the two `andi` come out swapped) | 4 |
| one unused word between the 12-byte buffer and the word local, the steps still on one line | 30 |
| both | 0 |

The same match reached from the saved best, in order (isolated judge, each step on top of the last):

| edit | score |
|---|---|
| `f(x) != ((s8 *) p)[3]` with the byte first | 8425 |
| `register s8` for the local loaded with `lb` from a global | 8908 |
| `register s8` for the local set to `E + 1` | 8375 |
| `g(f(x))` through a `register s8` local of its own | 8110 |
| the table's index read as `s8` | 7915 |
| both centred positions, `x = K - width(font, s) / 2;` before the call (one alone 10958) | 5170 |
| the literal beside the first one, `y = 0xB4;` | 4855 |
| `x`, `y` set once before the `if` and stepped between the calls, `y` a `u16`, the width in a plain local | 1035 |
| the library alone (`paired_call_argument_inline`, `m2c_slot_rows_ido_operand_shapes`) | 23 |
| `char text[12]; s32 pad; s32 width;` below the registers | 0 |

What each shows at -O1:

- `sll 24; sra 24; or` back into the same `$sN` is a `register s8` local; `andi 0xFFFF; or` is a `register u16`.
- A call's result compared with a cast subscript written second is stored to the frame and loaded back; with the byte
  first, or read as a record member, the branch reads `$v0` itself (865 -> 5 in one of the test states).
- `p + i * 0x14 + 0x34` adds the scaled index first; `(p + 0x34) + i * 0x14` or an element of a record array keeps the
  pointer first (5 -> 0).
- Homes run down from the frame's top in declaration order, register locals included, each of its own width, so the
  buffer's size is what is left above its offset. `char text[16]` without the pad gave 17, 12 without the pad 4.

The unused word is only known by its place in the frame: what the source had there is a guess.

Failed or neutral: `*(s8 *)(p + 3)` and `(s8) p[3]` for the compared byte (865, unchanged); `v <= G` or `G >= v` (the same
code). `prove_chain.py --families all` from the saved best stopped at 8555 after its 400 judged variants.

decomp-repair #4406 has the first seven steps as rules (`call_result_compare_after_byte`,
`register_word_local_signed_byte_load`, `register_word_local_signed_byte_sum`,
`nested_call_argument_signed_byte_register`, `byte_subscript_signed_table_index`,
`centred_call_argument_register_local`, `call_literal_argument_register_local`): 8630 -> 4855. The stepped positions and
the buffer's size are on the repair list. All of this is one function; no controlled test was made.
