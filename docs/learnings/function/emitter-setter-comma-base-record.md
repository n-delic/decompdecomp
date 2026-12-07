---
title: An IDO emitter setter: m2c's comma byte base hid the record, 30 -> 0
kind: function
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-07
---

What the function (or case) looked like and the exact compiler and flags:

A 41-instruction setter in an N64 game's audio emitter code (`ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm
-Wab,-r4300_mul`): a `u8` emitter id, an assert that it is below a `u16` count, then a call and one `s32` store into the
emitter's 0xB4-byte record. The saved best (30) was m2c's: `extern s32 G;`, the store as
`*((s32 *) (((0, (char *) (G + ((((u32) arg0) & 0xFF) * 0xB4)))) + 0xA8)) = 0x10;`, the test as
`(((s32) (((int) arg0) & 0xFF)) + 1) > N`, two phantom locals (`u32 temp_v0 = N;`, `register s32 sp1C = arg0 & 0xFF;`)
and a stray fourth `fault_assert` argument. Its frame was 0x30 where the target's is 0x20.

The source change, and the measured result before and after (scores, the judge used):

The matched sibling setter in the same file was the spelling: `extern Emitter *G;`, `G[arg0].unkA8 = 0x10;`,
`if (!(arg0 < N)) fault_assert(...3 args...); if (arg0 < N) { call(D, arg0); store; }`, no locals: 0 (app judge).
Measured steps from the saved best with `fast_judge.py`:
- the record alone (`extern Record *G; G[(u32) arg0 & 0xFF].unkA8`): 30 -> 7;
- record + phantom locals and stray argument dropped: 2 (one spill slot, 0x18 vs 0x1c);
- all of that with the `& 0xFF` masks of the `u8` parameter dropped and the test as `!(arg0 < N)`: 0.
- Phantom locals and arity alone, keeping the byte-offset store: still 30 (frame 0x28). The record is the step.

decomp-repair `pointer_global_record_index` already writes this record, but did not fire: m2c's `(0, X)` comma around
the byte base made its access reader give up. It now strips a literal left comma operand (decomp-repair PR in the
report); from the record child the library's chain reaches 2 by itself (`reload_temp_inline`).

Failed experiments that would otherwise be repeated:

Keeping `extern s32 G` and writing the store as `*(s32 *)((char *) G + arg0 * 0xB4 + 0xA8)`: 1085. Only the typed
record re-reads the `u8` id from its parameter home (`lbu $t8, 0x23($sp)`) as the target does.

What is controlled evidence and what is one function:

One function; the record step agrees with the sibling setter the family was written from (6 -> 0). The last 2 -> 0
(masks plus `!(a < N)` together) is not yet a library step.
