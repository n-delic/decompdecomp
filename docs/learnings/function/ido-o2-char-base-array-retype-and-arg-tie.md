---
title: IDO -O2 raw char-base pointer array indexing causes aliasing reloads and frame growth, and uopt $a1/$a2 tie-breaking on varargs
kind: function
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

- `func_8022CB48` (`handleRetraceRspTasks`, 200 instructions) in `aero-fighters-assaul` (N64), built with `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`.
- Saved best started at score **547** with:
  - `extern char gRspTaskPtrs[];`, a cached local `char *__base_D_80278720 = gRspTaskPtrs;`, and an `int temp;` used for `temp = gRspTaskQueueWriteIdx; *(s32 *)(__base_D_80278720 + (temp * 4)) = sp34;` and `temp = gRspTaskSlotOffset * 4; if (*(s32 *)(__base_D_80278720 + temp) != 0)`.
  - Frame size `0x40` vs target `0x38`, two extra loads (`lw $t9, 0x34($sp)` and `lbu $t1, ($s0)`) because IDO `-O2` treated the raw `*(s32 *)(char_ptr + ...)` store as potentially aliasing `gRspTaskQueueWriteIdx` and `sp34`, and `lbu $a1, 0x37($sp)` vs `lw $a1, 0x34($sp)` from `(u8) sp34` in `debugPrintf`.
  - Five register differences on `gRspTaskStateChar`: `$a1` instead of target `$a2`, with `move $a2, $a1` instead of `move $a1, $a2`.

The source change, and the measured result before and after:

1. **Retype `extern char gRspTaskPtrs[]` -> `extern void *gRspTaskPtrs[2]`, index directly (`gRspTaskPtrs[gRspTaskQueueWriteIdx] = sp34;`, `gRspTaskPtrs[gRspTaskSlotOffset] != NULL`), drop `__base_D_80278720` and `temp`, and drop `(u8)` cast on `debugPrintf(sUvScHandleRetraceUnknownTaskFmt, sp34)`**: **547 -> 33**.
   - Eliminated both aliasing reloads (`lw $t9, 0x34($sp)` and `lbu $t1, ($s0)`), fixed `lbu $a1, 0x37($sp)` -> `lw $a1, 0x34($sp)`, and shrank the stack frame from `0x40` to `0x38`.
2. **Declare `void *sp34;` before `void *var_s0;`**: **33 -> 25** (IDO allocates stack locals highest-offset-first in declaration order; moved `sp34` from `0x30($sp)` to `0x34($sp)`).
3. **Break IDO `uopt` `$a1`/`$a2` tie on `gRspTaskStateChar`**: **25 -> 0** (byte-identical, 200 instructions).
   - ROM format strings show `sDbgMsgRspTimeoutWakeup` (`"RSP timeout on %c, sending wakeup...\n"`) takes 1 arg and `sDbgMsgRetraceAudioBusy` (`"_uvScHandleRetrace: audio still busy\n"`) takes 0 args, while `sDbgMsgRdpTimeoutWakeup` (`"RDP timeout on %c [%d], sending wakeup...\n"`) takes 2 args.
   - `compiler_passes(passes=["ugen"])` showed `uopt` gave `gRspTaskStateChar` `$a1` over `$a2` whenever `$a1` and `$a2` tied (uopt tries `$a1` before `$a2` on ties), and `as1` hoisted the `move $a1, $a2` (or `$a2, $a1`) from the `sDbgMsgRspTimeoutWakeup` call into the delay slot of `beqz $a3`.
   - Writing `debugPrintf(sDbgMsgRspTimeoutWakeup, (gRspTaskStateChar | 0), gRspTaskStateChar, gRspTaskPendingFlag);` and 0-arg `debugPrintf(sDbgMsgRetraceAudioBusy);` (scaffolding: `(gRspTaskStateChar | 0)` avoids attaching an `$a1` preference to `gRspTaskStateChar` while still emitting `or $a1, $a2, $zero`, the bare second arg attaches `$a2`, and the third arg pins `gRspTaskPendingFlag` to `$a3`) reached **0**. (`(gRspTaskStateChar ^ 0)` also scored **0**.)

Failed experiments that would otherwise be repeated:

- `prove_chain.py --families all --max-judged 0` on the score-25 candidate: 434 children scored, none improved on 25.
- Other IDO toolchains/flags on the score-25 candidate: `ido-7.1 -O3` (25), `ido-6.0-tables4 -O2` (25), `ido-5.3 -O2` (25), `ido-7.1-ncc -O2` (failed to compile).
- Faithful 1-arg `sDbgMsgRspTimeoutWakeup` + 0-arg `sDbgMsgRetraceAudioBusy`: 535 (`gRspTaskStateChar` landed in `$a2`, but `gRspTaskPendingFlag` took `$a1` instead of `$a3`, blocking the delay-slot hoist).
- 2-arg `sDbgMsgRspTimeoutWakeup` + 0-arg `sDbgMsgRetraceAudioBusy`: 165 (`gRspTaskPendingFlag` took `$a1`, `gRspTaskStateChar` took `$a3`).
- Structured `else if` chains (no early returns), swapping `extern` declaration order, varargs `debugPrintf(const char *, ...)` prototype, `unsigned char` / `char` declarations, local `u8`/`s32` copies of `gRspTaskStateChar` or `gRspTaskPendingFlag`, `(gRspTaskStateChar + 0)`: all stayed at 25 or regressed (35–555).

What is controlled evidence and what is one function:

- Single function (`func_8022CB48` / `handleRetraceRspTasks`). The `extern char X[]` + `char *__base = X` + `*(T *)(__base + idx * 4)` -> `extern T X[]` + `X[idx]` retype is a general IDO `-O2` anti-aliasing and frame-size fix; the `(gRspTaskStateChar | 0)` varargs tie-breaker is disclosed scaffolding specific to the last 5 register rows.
