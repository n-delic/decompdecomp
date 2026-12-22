---
title: IDO -O2 controller pak ID repair: u64 serial numbers, the flag's halfword before the bank byte, and three words between the frame's blocks
kind: function
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

libultra's controller pak ID repair (212 instructions) in an N64 puzzle game whose default profile is `-O1 -mips1`. Its saved
best was 28016 under that default, with a closer attempt at 539 under the profile above. `beql`/`bnel` and filled slots say
`-O2 -mips2`. It writes a new ID, probes each bank of the pak with a 32-byte block, then stores the ID in four pages and
reads one back.

- `lw 0xC(q); lw 8(q); sw 0xC(p); sw 8(p)`, low word first and both loads before both stores: one `u64` member copied.
- `lhu 0x18(q); sb 0x1A(p); ..; sh 0x18(p)`: the halfword's statement comes first in the source and as1 moves the byte store
  up behind its load. m2c writes the statements in the order of the stores.
- The frame gives the declarations: one word above `temp[32]` at `0x7C`, `comp[32]` at `0x5C`, then three words (the flag, the
  loop counter, the bank) before `index[4]` at `0x48`.
- `lbu; lbu; beql` four times a pass: one compare loop over 32 bytes that IDO unrolled.

The source change, and the measured result before and after (scores, the judge used):

`fast_judge.py`, under the profile above; the app then recorded 0. Written from the SDK's shape with typed records it was 0 at
the first compile. From the 539 attempt (hand-written, words read by offset), one edit at a time:

| edit | decomp-repair | score |
| --- | --- | --- |
| the closer attempt | | 539 |
| the serial numbers as two `u64` copies | `low_first_word_pair_u64_copy` | 131 |
| the halfword's statement before the byte's, its `? 1 : 0` flag as a local | `masked_halfword_store_before_byte` | 6 |
| the page array declared below every scalar | `ido_local_array_declared_last` | 0 |

From m2c's draft:

| edit | decomp-repair | score |
| --- | --- | --- |
| m2c's draft | | does not compile |
| the blocks as arrays, the walks and gotos as loops, one status local, the bank a word | `m2c_pak_bank_probe_frame_blocks` | 675 |
| the serial numbers | `low_first_word_pair_u64_copy` | 140 |
| the halfword's statement first | `masked_halfword_store_before_byte` | 0 |

The three new rules are decomp-repair #4569.

Failed experiments that would otherwise be repeated:

- Edits alone from 539: the order without the flag local 419, the flag local without the order 689, the declarations 567. After
  the `u64` copies the order alone gives 11 and the flag local alone 146.
- The exact source under `-O2 -mips1`: 4110. Under the default `-O1 -mips1`: 41238.
- The bank kept as m2c's `s8`: 1045 where a word gives 717 (before the later edits).
- Writing the bank loop as `do { } while` instead of m2c's gotos changed nothing (717 both ways).

What is controlled evidence and what is one function:

The scores are controlled edits on this one function. That IDO moves a doubleword low word first, and that as1 (not uopt) moves
the byte store, are read from the output and are hypotheses about the compiler.
