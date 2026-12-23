---
title: Six alignment-tested block copies are memcpy, each destination read into a local first (KMC GCC 2.7.2)
kind: function
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

A 323-instruction N64 function (KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2) that looks up a source entry in one of two
tables (`tbl = A; if (arg2) tbl = B;`), then copies its 0x200-byte block to the entries of four of six other tables,
each found by the same lookup call (five arguments, the fifth `1` on the stack at `0x10($sp)`). Each copy in the
target is GCC's builtin `memcpy` of unknown alignment: `or $v0, src, dst; andi 3; beqz`, a `lwl/lwr/swl/swr` loop and a
`lw/sw` loop of 16 bytes, both ending at `src + 0x200`.

The source change, and the measured result before and after (scores, the judge used):

The app's judge (`fast_judge.py`, then `compile_and_diff`):
- The saved best's hand loops (aligned path only, in a `#define`) written `memcpy(D, S, 0x200)`: 26058 -> 1743.
- `s8 arg0` as `s32` (the target copies `$a0` and sign-extends it at each call): 1443.
- The table select written as the call in both arms, `if (arg2) { src = f(B, ..); } else { src = f(A, ..); }`: 525.
  With one call after the select, cse makes the stack argument's `1` one pseudo with the next call's (same extended
  block), kept in `$s0` over the call; with a call in each arm the join separates them, each call loads its own
  (`addiu $v0, $zero, 1; sw $v0, 0x10($sp)`), and jump2 cross-jumps the two calls back into one.
  The library's `override_store_split` does this step.
- Each destination assigned to a pointer local first, `dst = *(void **)((u8 *)f(T, ..) + 0x14); memcpy(dst, src, 0x200);`:
  0. With the read inside `memcpy`'s argument the builtin loads it straight into its own pointer (`lw $a3, 0x14($v0)`);
  through the local it is copied (`lw $v0, 0x14($v0); move $a3, $v0`), as the target has it.
  decomp-repair rule `memcpy_call_destination_local`.

Failed experiments that would otherwise be repeated:

The fifth argument's prototype type (`s8`, `s16`, `u8`, `u16`, `s32`) changes nothing (1443 each).

What is controlled evidence and what is one function:

One function; each step was judged alone in order, and the library rules reproduce the last two from the C before them.
