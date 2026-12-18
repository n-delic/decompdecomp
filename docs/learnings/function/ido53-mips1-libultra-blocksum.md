---
title: IDO 5.3 -O2 -mips1 load-delay epilogue and scheduling in libultra __osBlockSum
kind: function
compiler: ido-5.3 -O2 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-18
---

What the function (or case) looked like and the exact compiler and flags:

57-instruction N64 libultra Controller Pak checksum helper (`__osBlockSum`) in an `ido-7.1 -O2 -mips2` project. The saved best scored **240** under the project's `ido-7.1 -O2 -mips2` profile and **180** under autopilot's `ido-5.3 -O2 -mips2` probe. Under `ido-5.3 -O2 -mips2`, the only remaining differences were:
1. Early-exit epilogue: target emits `lw $v0, 0x58($sp); b .Lc4; lw $ra, 0x2c($sp)` whereas `-mips2` puts the return-value load in the branch delay slot (`b .Lbc; lw $v0, 0x58($sp)`).
2. Loop call setup: target schedules `move $a2, $t7` after `lw $a0, 4($s3); lw $a1, 8($s3)` whereas `-mips2` schedules `move $a2, $t7` immediately after `andi $t7, $a2, 0xffff`.

Both differences are MIPS I (`-mips1`) load-delay scheduling signatures of `ido-5.3 -O2 -mips1` (standard for prebuilt N64 `libultra_rom.a` objects).

The source change, and the measured result before and after (scores, the judge used):

- Saved best under `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`: **240** (`fast_judge.py` / app judge).
- Saved best under `ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm`: **180** (`fast_judge.py`).
- Saved best under `ido-5.3 -O2 -mips1 -G 0 -non_shared -Xcpluscomm` (and with `-Wab,-r4300_mul`): **0** (byte-identical).
- Clean libultra `OSPfs` C (`for (i = 0; i < 8; i++)`, `s32 ret = 0;`, `*sum = *sum + __osSumcalc(data, 32);`, typed `func_80245710(..., u16, u8 *)`, no `do { } while (0)` scaffolding) under `ido-5.3 -O2 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul`: **0** (byte-identical, confirmed and saved via MCP `suggest`).

Failed experiments that would otherwise be repeated:

- 68 prior attempts across `ido-7.1 -O2 -mips2` and `ido-5.3 -O2 -mips2` (including `s32 err` early-exit temps, `u16 *sum` locals, `do { } while (0)` fences, and statement reordering) could not move the `-mips2` delay-slot `b .Lbc; lw $v0, 0x58($sp)` epilogue or the `move $a2, $t7` schedule.
- `ido-5.3 -O1 -mips2` scored **6771**; `ido-5.3 -O2 -mips3 -32` scored **1310**.
- Stripping `do { } while (0)` from the `do { ... } while (i != 8)` saved best without switching to `for (i = 0; i < 8; i++)` + `s32 ret = 0` scored **50** under `ido-5.3 -O2 -mips1` (swapped `$s2`/`$s3` for `arg0`/`arg2`); the standard libultra `for` loop + `OSPfs` struct binds `$s2`/`$s3` cleanly at **0** with zero scaffolding.

What is controlled evidence and what is one function:

- Controlled on this function: switching only `-mips2` -> `-mips1` on the identical saved source dropped `ido-5.3 -O2` from **180** to **0** (byte-identical).
- One function (`__osBlockSum`): when an N64 libultra function scores closer under `ido-5.3 -O2 -mips2` than `ido-7.1` and the remaining diff is a load moved out of a branch delay slot (`lw $v0; b epilogue; lw $ra`), probe `ido-5.3 -O2 -mips1` before spending source-rewrite attempts.
