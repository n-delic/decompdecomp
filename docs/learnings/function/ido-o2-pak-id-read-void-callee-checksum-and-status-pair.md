---
title: IDO -O2 cartridge ID read is a u8 checksum loop, one status local and a void copy callee
kind: function
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

libultra's Game Boy pak ID read (110 instructions) in an N64 puzzle game whose default profile is `-O1 -mips1`. After 89
attempts the saved best was 8010 under that default and 2253, unchanged, under the profile above. `bnel`/`beql` in the target
say `-mips2`. The routine reads the status with one retry, reads 0x60 bytes into a stack buffer, compares a logo, sums 26 header
bytes into a byte, copies the header out and maps one byte of it through a table.

- Two bytes added first, then a loop of four a pass, each sum masked with `andi 0xff`: IDO unrolled one
  `for (i = 0x34; i < 0x4E; i++) sum += temp[i];` with a `u8` sum (26 = 4 * 6 + 2).
- `$v0` tested and `$a3` returned, copied after each call: one status local, not two.
- `lbu $v0` for a value loaded just after a call whose result is not used, where ours had `lbu $v1`: the callee is `void`.
  Declared `s32 f();`, IDO keeps `$v0` out of use after the call.

The source change, and the measured result before and after (scores, the judge used):

`fast_judge.py`, under the profile above. The SDK's shape written with typed records was 75 at the first compile:

| edit | score |
| --- | --- |
| typed records, `sum += 0x19; if (sum != 0)` | 75 |
| `if (((sum + 0x19) & 0xFF) != 0)` | 15 |
| the copy callee declared `void` | 0 |

The same function from the saved best, one named edit at a time:

| edit | score |
| --- | --- |
| saved best | 2253 |
| the unrolled checksum as one `for`, counter declared first, byte array last | 243 |
| the `return v;` inside the last block, just before the same `return v;`, dropped | 43 |
| the status pair as one local, its reuse as a table index written as the read | 15 |
| the copy callee declared `void` | 0 |

The app applied the exact source with `suggest`, so this function's profile is now `-O2 -mips2`.

decomp-repair #4399 has the first three as JSON rules (`peeled_byte_checksum_for`, `block_tail_same_return_drop`,
`status_pair_one_local`); `unused_result_callee_void` was there already. Together they take the saved best to 0 under this profile.

Failed experiments that would otherwise be repeated:

- The table index held in the sum's local: 90. In the loop counter: 2150 (IDO then stops unrolling the loop). In a `u8` local of
  its own: 15, no change. None of them frees `$v0`; the callee's type does.
- The status pair merged while its second name still holds the table index: 294, from 43.
- `void` alone from the saved best: 2253, no change. It pays only once the rest is right.
- The exact source under `-O2 -mips1`: 2080. Under the default `-O1 -mips1`: 10655.

What is controlled evidence and what is one function:

The scores are controlled edits on this one function. That IDO reserves `$v0` after a call with a declared result is seen in
other entries too (`ido-void-callee-nonvoid-return`); it is a hypothesis about uopt, whose source is not public.
