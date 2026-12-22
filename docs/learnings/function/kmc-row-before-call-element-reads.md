---
title: A table row set before the call, its stepped element read as a record member (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

A 154-instruction N64 racer waypoint update (KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`) calls a setter with its four
arguments, takes the vector from one point of the racer's record row (`gRacerRecords`, 0x2C8-byte records, a `V3 pts[4]`
member at 0x6C) to the object's position, sums its squares, and either re-anchors the object (two calls) or normalizes
the vector through `sqrtf`. The saved best scored 2355 (35 attempts by small models).

The target computes the row before the call: `sll`/`addu` chains for `i * 0x2C8` into `$s0`, `lui`/`addiu` of the table,
`jal` with `addu $s0, $s0, $v0` in its delay slot; after the call `addu $s0, $s0, $v0` adds `arg2 * 12` into the row's
own register and the three loads carry the field offsets (`lwc1 $f0, 0x6C($s0)`, `0x70`, `0x74`).

Edits from the saved best, each judged with the app's standalone judge (`fast_judge.py`), then confirmed by the app:
- the hand-written NaN retry `if (norm != norm) norm = sqrtf(sumsq);` dropped (the builtin `sqrtf` already expands to
  `sqrt.s; c.eq.s; bc1t` with the library call as fallback): 2355 -> 785 (`sqrtf_nan_fallback`);
- the callee given the four arguments its matched C takes (the target leaves `$a0`..`$a3` set): 655
  (`live_register_call_arguments`);
- the row (`base = (u8 *)(idx * 0x2C8) + (u32)gRacerRecords;`) moved above the call, the step `base = base + arg2 * 0xC;`
  dropped and the reads written as the element's members, `rec->pts[arg2].v[k]` on a `Rec *` (or, with no typedef,
  `((struct { char pad[0x6C]; f32 e[1][0xC / sizeof(f32)]; } *)base)->e[arg2][k]`): 30;
- the first loop's own counter merged into the later loops' (`loop_counter_chain`): 0.

Failed experiments that would otherwise be repeated:
- the move above the call alone (with the counters merged and the `idx` copy dropped): 480; typed reads with the row left
  after the call: 655. Only the two together pay off.
- the step folded into byte sums, `*(f32 *)(base + arg2 * 0xC + 0x6C)`, in every operand order (`arg2 * 0xC + base + 0x6C`,
  `base + 0x6C + arg2 * 0xC`): 20, the one `addu` with its operands in the other registers. The row base's own spelling
  (`gRacerRecords + i * 0x2C8`, `&gRacerRecords[i * 0x2C8]`, `(u8 *)&((Row *)gRacerRecords)[i]`) changes nothing there.
- struct-free element casts, `((f32 (*)[3])(base + 0x6C))[arg2][k]` and `((V3 *)(base + 0x6C))[arg2].v[k]`: 20; a pointer
  local `p = (f32 *)(base + 0x6C) + arg2 * 3;`: 550. Only an array member of a record pointer gave the target's `addu`.
- the library alone, uncapped (`prove_chain.py --max-judged 0`) from 655: `temporary_hoist` 210 (the `idx * 0x2C8` product
  hoisted above the call as a temporary), `loop_counter_chain` 180, then no child of 1228 improves; every module and all
  627 rules of decomprepair 0.6.1140 on that state give nothing under 180.

What is controlled evidence and what is one function: one function. The rule that writes the combined step,
decomp-repair `row_before_call_element_reads` (RetroReversing/decomp-repair#4331), was checked on the 655 state (one
child, 30, then `loop_counter_chain` 0), on the matched source (no child) and on the 655 state with one more read of the
row after the vector (no child). The reason the record member's index lands as `addu row, row, idx` while byte sums do
not is a hypothesis from the dumps' shape (GCC 2.7.2's expansion of an array member's address), not traced in the
compiler's source.
