---
title: IDO -O2 controller pak file search is one directory record scanned by counted loops
kind: function
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

libultra's controller pak file search (106 instructions) in an N64 puzzle game whose default profile is `-O1 -mips1`. After 71
attempts the saved best was 9492 under that default, and another source 718 under the profile above. `bnel`/`beql` and filled
branch slots in the target say `-O2 -mips2`. The routine checks the pak, reads each 32-byte directory entry into the frame,
compares its two codes, then its 16-byte and 4-byte names against the arguments, and returns the index.

- m2c shows the entry as three locals, `M2C_UNK sp60; u16 sp54; s32 sp50;`, because the target ends its two walks at
  `$sp + 0x60` and `$sp + 0x54`. Those are not locals: they are IDO's own end addresses for `dir.game_name[i]` (0x10 bytes) and
  `dir.ext_name[i]` (4 bytes), walked from the record's start (`lbu 0x10($v0)`, `lbu 0xC($v0)`).
- m2c types the walk `s32 *` and writes `+= 1`, a step of four: the draft is both wrong and refused by the compiler.
- `sw $a1, 0x7C($sp)` with `andi $s7, $a1, 0xFFFF`: a `u16` parameter.

The source change, and the measured result before and after (scores, the judge used):

`fast_judge.py`, under the profile above. Written from the SDK's shape with typed records it was 0 at the first compile.
From m2c's draft, one named step at a time (each the library's own child):

| edit | decomp-repair | score |
| --- | --- | --- |
| m2c's draft | | does not compile |
| the entry as one record, both walks as `for` with `break` | `m2c_directory_entry_name_scans` | 674 |
| the outer goto loop as `for` | `guarded_goto_block_step_for` | 619 |
| `u16` parameter, its mask dropped | `m2c_masked_halfword_parameters_u16` | 18 |
| the two status locals as one | `disjoint_local_merge` | 12 |
| its declaration first | `allocation_lever` | 5 |
| `rec.code == arg` for `arg == rec.code` | `memory_equality_operand_swap` | 0 |

The first three are new JSON rules and the last one was extended (decomp-repair #4419). The app applied the exact source with
`suggest`, so this function's profile is now `-O2 -mips2`.

Failed experiments that would otherwise be repeated:

- Scalars and a separate buffer for the entry (`s32 sp50; u16 sp54; u8 buf[16];`), in every declaration order: 718 to 723 in
  earlier sessions. The three have to be one record.
- With two status locals the frame is 8 bytes too large (18), wherever the locals are declared around the record: seven orders
  gave the same 18. Merging them is what moves it.
- `u32` for the game code: no change.
- The second comparison's operands exchanged instead of the first's: 10, from 5.
- The exact source under `-O2 -mips1`: 2180. Under the default `-O1 -mips1`: 17152.

What is controlled evidence and what is one function:

The scores are controlled edits on this one function. That m2c's locals above an entry are only IDO's loop end addresses is
read from the target and confirmed by the match.
