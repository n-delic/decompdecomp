---
title: SN 2.8.1 record-table append is one struct assignment
kind: function
compiler: sn-n64-281 -G0 -mips3 -O2
evidence: observation
date: 2026-12-14
---

What the function (or case) looked like and the exact compiler and flags:

An N64 bowling game's 31-instruction append: if the count global is below 450 and the argument record's word at 0x10
is set, copy the 0x30-byte record into `table[count]` and increment the count. The target's copy is the block-move
loop (`lw $a3/$t0/$t1/$t2; sw ...; addiu 0x10; bne`) with the source cursor left in `$a0`. Built by SN 2.8.1
(`-G0 -mips3 -O2`), not the project's KMC 2.7.2.

The source change, and the measured result before and after (scores, the judge used):

Saved best (m2c loop, `(void)` signature, uninitialised cursor): 220 under KMC. The plain C
`((Rec30 *) D_8009DB1C)[D_8009DB20] = *arg0; D_8009DB20 += 1;` with `Rec30 *arg0` is 360 under KMC (an extra
`move $a3,$a0` and a `lui $at` store) and 0 under sn-n64-281 with or without `-mfp32` (fast_judge; app trial EXACT,
applied with suggest). decomp-repair `word_loop_struct_assign` (#3234) now writes it from the saved best: 0 under SN.

Failed experiments that would otherwise be repeated:

A hand-written word loop over `s32 *` cursors: KMC 615-ish (loop pass reduces the offsets). `D_8009DB1C` typed
`Rec30 *` with `[D_8009DB20++]`: 890 KMC / 705 SN. A `dst` pointer local: 360 KMC / 215 SN.

What is controlled evidence and what is one function:

One function. The `move $a3,$a0` before KMC's block move with SN 2.8.1 reusing `$a0` is a cheap profile clue for
struct copies in this game.
