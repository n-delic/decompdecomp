---
title: IDO -O2 asset loader reads its callback tables in the test and again in the call, with no function pointer local
kind: function
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

An asset loader (164 instructions) in an N64 puzzle game whose default profile is `-O1 -mips1`: it reads a 16-byte record into
the frame, allocates, decompresses, then calls a "loaded" and a "ready" callback picked from two tables by the record's type, and
keeps a counted slot per asset. After 92 attempts the saved best was 11027 under the default profile and 440 under the one above
(`beql` and loads used at once say `-O2 -mips2`). What the target showed:

- `lh $a0; lui $v1; sll $t0; addu $v1; lw $v1; move $a0, $t0; beqz $v1; nop; jalr $v1`, then `lh $a0; sll; move $a0` again after
  the call: `if (T[r.type] != NULL) { T[r.type](p); } if (U[r.type] != NULL) { U[r.type](p); }`. IDO joins the two reads itself; the
  copied index is its partly redundant expression, not a local. With m2c's `fn = T[i]; if (fn != NULL) { fn(p); }` the pointer is in
  `$v0` and the index in `$v1`.
- `$v0` unused after the decompressor's call: that callee returns a value here, though its own matched C is `void`
  (the reverse of `unused_result_callee_void`).
- `lw $t4, %lo(G); lw $t5, 0x54($sp)` before the table load of a later argument: `src = G + r.offset;` on its own line before the call.
- `lw $t9, 0x60($sp)` in the `beql` slot: the parameter's store comes first, `p->count = id; p->unk4 = 0;`.
- `lw $a0, 0x44($sp)` before the callback on the already-loaded path, a slot nothing writes: the original passes its `ptr` local
  before setting it. It is the same local as the one in `$s0` elsewhere, and it gives the record's place in the frame.

The source change, and the measured result before and after (scores, the judge used):

`fast_judge.py`, under the profile above. Written from the target with typed records:

| edit | score |
| --- | --- |
| typed records, both callback tables read twice, `void` decompressor | 841 |
| two more words declared below the pointer | 520 |
| the source address in one of them, set before the call | 440 |
| the parameter's store before the zero | 120 |
| the decompressor declared `s32` | 0 |

From the saved best under that profile, by library steps:

| step | score |
| --- | --- |
| saved best | 440 |
| `independent_statement_swap` (the two stores) | 120 |
| `void_callee_nonvoid_return` (the decompressor) | 90 |
| `callback_table_local_inlined`, all five callbacks at once, the local's declaration gone | 0 |

The app applied the exact source with `suggest`, so this function's profile is now `-O2 -mips2`.

decomp-repair #4444 has the last step and two for m2c's draft (`callback_table_shared_index_split`, `global_sum_argument_staged`,
87 -> 21) as JSON rules. From the draft the library reaches 1228; the frame record m2c leaves as loose `spNN` locals
(1228 -> 690) is on the repair list.

Failed experiments that would otherwise be repeated:

- The callbacks inlined one at a time from 90: only the first table's two 3 (stack rows), all but one of those 43, all four plain ones 53.
  The rest is the function pointer local's own frame word: it goes only when all five places are rewritten.
- The match relies on one unused `s32` local below the pointer and two unused words above the record; without them 31 and 7, stack rows only.
