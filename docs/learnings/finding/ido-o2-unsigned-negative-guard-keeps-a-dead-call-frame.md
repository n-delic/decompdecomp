---
title: IDO -O2, a frame with $ra saved and no jal is a call behind an unsigned-below-zero test, and &param homes $a0
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

- A 9-instruction N64 setter: `addiu $sp, -0x18; sw $ra, 0x14($sp); sw $a0, 0x18($sp); li $t6, 1; sb $t6, 0x24($a0);
  lw $ra; addiu $sp; jr $ra; nop`. No `jal`, and `$a0` is stored home but used directly.

The source change, and the measured result before and after (scores, the app's judge):

| Source | Score |
|---|---|
| `arg0[0x24] = 1; if (0) { f(arg0); }` and every other `if (0)`, `while (0)`, `return; f();` spelling at -O2 (leaf) | 810 |
| the same at `-O1 -g3` (frame kept, but `lw $t7, 0x18($sp)` reloads the parameter for the store) | 105 |
| `arg0[0x24] = 1; if ((u32) arg0 < 0) { f(arg0); }` (frame, `$ra`, no `jal`, no home store) | not exact |
| `arg0[0x24] = 1; if ((u32) arg0 < 0) { f(&arg0); }` | 0 |

- uopt removes an `if (0)` call before it decides the frame, so the function becomes a leaf. An unsigned value
  compared `< 0` is folded only later: the call is gone but the frame and the `$ra` save stay (ido-5.3 and 7.1 alike,
  `-O2`, `-O2 -g3` and `-O3`).
- `-O1` never uses a parameter from `$a0` once the function is non-leaf: it reloads it from its home. At `-O2` the
  home store with no reload comes from the parameter's address escaping (`&arg0`); a struct passed by value
  (`typedef struct { u8 *p; } S; f(S s)`) does the same.
- `-O2 -g3` leaves branch delay slots unfilled like `-O1 -g3`; `-O2` alone leaves `jr $ra; nop` unfilled after a
  `lw $ra` epilogue too, so an unfilled return slot is no proof of `-g3`.

What is controlled evidence and what is one function:

- One function. The test and the callee are invented (scaffolding for a disabled call whose test the target cannot
  show); the frame mechanism was checked on small units under both IDO versions. decomp-repair rule
  `late_dead_call_unsigned_negative_guard`.
