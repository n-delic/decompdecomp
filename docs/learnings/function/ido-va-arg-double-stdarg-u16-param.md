---
title: ido va arg double stdarg u16 param
kind: function
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: observation
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

- `aero-fighters-assaul/func_802001AC` (106 instructions, SGI IDO 7.1 `-O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`).
- Variadic audio-ear property setter (`_aear.c`, `faultAssert("earId < AUD_NEARS", "_aear.c", 0x52)`) whose saved best (score 840) was an m2c draft with four fixed `s32` parameters, `int *__repair_home0 = &arg0;`, SSA-split `va_arg` alignment temporaries, `case 0:` falling through into `default:`, and three `f64` switch arms (`case 1`, `case 2`, `case 4`) lowered from SGI IRIX `<stdarg.h>`'s 3-way `double` `va_arg` macro (`& 1` -> `+ 7, - 0x16`; `& 2` -> `+ 0xA, - 0x28`; else `((+7) & ~7) + 8`).
- Target prologue homes `$a0..$a3` at `0x20($sp)..0x2c($sp)`, loads the first parameter via `lhu $t6, 0x22($sp)`, and starts the `va_list` cursor at `addiu $v0, $sp, 0x24`.

The source change, and the measured result before and after (scores, the judge used):

- Measured with `fast_judge.py` (`ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`): **840 -> 0 (byte-identical)** on the first compile:
  1. True variadic signature with narrow first parameter: `void func_802001AC(u16 earId, ...)` so `earId` homes at `0x20($sp)` and loads via `lhu 0x22($sp)`, and `va_start(ap, earId)` (`(char *)(&earId + 1)`) yields `0x24($sp)` directly without `__repair_home0`.
  2. Unified `char *` `va_list` cursor in a `while (1)` loop with `ap = (char *)(((int)ap + 3) & ~3); prop = *(s32 *)ap; ap += 4;` at the loop head and in `case 8`, and SGI IRIX `<stdarg.h>`'s 3-way `double` `va_arg` macro in `case 1`, `case 2`, and `case 4`:
     ```c
     #define va_arg_double(ap) \
         ((f64 *)(((int)(ap) & 1) ? ((ap) += 7, (ap) - 22) : \
                  (((int)(ap) & 2) ? ((ap) += 10, (ap) - 40) : \
                   ((ap) = (char *)((((int)(ap) + 7) & ~7) + 8)))))[-1]
     ```
  3. Separate `case 0: return;` and `default: debugPrintf(sMsgUnknownPropertyType, prop); return;` (reusing `$a1 = prop` already live from the switch head).
  4. Typed `0x50`-byte `AudioEar` struct array `extern AudioEar gObjXformTable[];` (`ear = &gObjXformTable[earId];`) and extern assertion string symbols `sAssertMsgEarIdLtAudNears` / `sAssertFileAear2`.

Failed experiments that would otherwise be repeated:

- None needed; the clean `<stdarg.h>` rewrite matched byte-identically on the first compile.

What is controlled evidence and what is one function:

- Single function observation (`aero-fighters-assaul/func_802001AC`, 840 -> 0). Same project has an 83% look-alike (`func_80201CE0`, 141 insns). Queued as `repair_queue.py` request `1797885813-70f0` to extend `va_arg_cursor_unify` with SGI IRIX 3-way `f64` `va_arg`, narrow `u16` first parameter homing, and `case 0` / `default` returns.
