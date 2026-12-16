---
title: IDO -O1 range test: fold the pre-bump byte read, decay a 3-byte record member (52 -> 0)
kind: function
compiler: ido-5.3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-16
---

What the function (or case) looked like and the exact compiler and flags:

A 67-instruction N64 range test (IDO 5.3 `-O1 -mips1 -G 0`): for each of `*arg0` entries, read a signed index
byte, point at the 3-byte record it names past a 7-byte header, and return 1 when `(arg1, arg2)` lies within 3 of
the record's two coordinate bytes in either direction. The saved best (52, after many Haiku sessions) had every
instruction but the frame (`addiu $sp, -0x10` against the target's `-8`), one `addu` with its operands swapped
(`addu $t0, $t9, $a0` against `addu $t0, $a0, $t9`) and the expression temporaries one register later than the
target's (`$t2` for `$t1`, ...). m2c had read the target's `lbu $t1, 7($t0); addiu $t0, $t0, 7` as
`register s32 temp_v; temp_v = p[7]; p = p + 7; if (arg1 >= temp_v && ...)`.

The source change, and the measured result before and after (scores, the judge used):

Measured with `fast_judge.py` (the app's `judge-worker`), confirmed by `compile_and_diff` (matched, 67
instructions, linked bytes identical).
1. Drop the local and read through the bumped pointer, `p = p + 7; if (arg1 >= p[0] && ...)`: 52 -> 5. The frame
   is right (IDO `-O1` gives every declared local a frame home, `register` ones too) and the temporaries fall into
   the target's registers. The `lbu 7($t0)` above the `addiu` is as1 filling the load's latency, not a source read
   (hypothesis from the output).
2. The record address as the decayed member array of a 3-byte record,
   `p = ((R3 *) arg0)[idx].b + 7;` with `typedef struct { u8 b[3]; } R3;`: 5 -> 0 (alone on the saved best:
   52 -> 47).

Decomp-repair families (Rust, RetroReversing/decomp-repair): `load_before_bump_fold` (step 1) and
`byte_stride_record_decay` (step 2). Each improves alone, so a greedy chain reaches 0 from the saved best;
`prove_chain.py --families all` on the library pinned then judged 136 children and none improved on 52.

Failed experiments that would otherwise be repeated:

- Step 2's other spellings all kept the index first (score 5 after step 1): `(u8 *)arg0 + ...`,
  `(u8 *)&((R3 *)arg0)[idx] + 7` (the record's address, not its member), `&((R3 *)(arg0 + 7))[idx].b[0]`,
  `&((R3 *)arg0)[idx].b[7]` (a member element), `(u8 *)((s32)arg0 + idx * 3) + 7`, `arg0 + (s32)idx * 3 + 7`,
  `arg0 + (idx * 3 + 7)`, `idx * 3 + arg0 + 7`, `&arg0[idx * 3 + 7]`. `(s8)arg0[i + 1]` for the index read is 10.
- Earlier sessions' notes: every variant that kept a third local (a `u8` or `s32` copy of `*arg0`, of `arg1`/`arg2`,
  block-scoped temporaries) had the 16-byte frame; dropping `register` spilled the counter (2911); reading
  `temp_t0[-7]` after the bump instead of `p[0]` was 155.

What is controlled evidence and what is one function:

One function. That a declared `register` local costs an IDO `-O1` frame slot agrees with
docs/learnings/function/ido-flood-fill-byte-register-frame.md. The operand order of the decayed member against the
record's address is this function only; `ido_record_element_index` is the two-stride form for global tables.
