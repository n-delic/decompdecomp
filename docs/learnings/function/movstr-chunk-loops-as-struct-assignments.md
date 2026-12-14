---
title: movstr chunk loops as struct assignments
kind: function
compiler: sn-n64-281 -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: verified
date: 2026-12-14
---

What the function (or case) looked like and the exact compiler and flags:

A 74-instruction N64 function (SN GCC 2.8.1, `-G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64`) that
saves a counter into a record, copies a 0x1C4-byte global record and a 0x5C-byte global record into it, then sets a
few fields and calls three helpers. The target holds two `movstrsi` expansions: a loop moving 16 bytes a turn through
`$a1`/`$a2`/`$a3`/`$t0` (`lw` x4, `sw` x4, both cursors `+= 0x10`, `bne` to the end address), then the 4-byte or
12-byte rest. Those four registers are free only because the function has no live arguments beyond `$a0` at that point.

The source change, and the measured result before and after (scores, the judge used):

The saved best (390, fast_judge = app) kept m2c's loops as `__repair_words4` chunk copies with fenced cursor steps,
read the 12-byte tail into `var_a1..var_a3` and passed those to a later one-argument call as phantom arguments
(initialised from `arg1..arg3` at entry, so the function also claimed four parameters; its callers pass two). The
loops compiled to the target's instructions in `$t0..$t3`. A search had also moved a `__repair_view4_s32` view (the
counter at `D_8008B3D8 + 4`) onto the copied record's symbol, which cost a wrong address.

| edit | score |
|---|---|
| saved best | 390 |
| both loops + tails as struct assignments | 420 |
| + phantom call arguments and their entry copies dropped | 300 |
| struct assignments + the view pointed back at `D_8008B3D8` | 120 |
| all three | 0 |

The written-by-hand source: `arg0->a = D_8007DA48; arg0->b = D_8007F618;` with record types of 0x1C4 and 0x5C bytes,
`arg0->unk14 = D_8008B3D8.unk4; D_8008B3D8.unk4 = func_8002AB14(0xF);` with a two-word record, two parameters.
`D_8008B3DC` read directly (`lw %lo(D_8008B3DC)`) scored 550: the target addresses the pair's base.

decomp-repair `chunk_loop_struct_assign` emits the combination as one child (proved: its child 4 from the exact
saved best judged 0). m2c's plain word-store loop was already `block_move_struct_assign`'s; it did not fire on the
search's chunk spelling.

Failed experiments that would otherwise be repeated:

- Struct assignments alone (420): the phantom arguments keep `$a1..$a3` live and push the block move into `$t0..$t3`.
- Reading the counter as the header's `D_8008B3DC` scalar (550).

What is controlled evidence and what is one function:

One function. The register rule (a `movstrsi` loop uses `$a1..$a3,$t0` only when those are not live) is GCC's
allocation, observed here, not checked in the compiler source.
