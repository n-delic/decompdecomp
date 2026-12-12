---
title: SN64 file loader: break 1,7 hang loops, an early parameter copy and the counter as the address temp (2484 -> 0)
kind: function
compiler: sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-12
---

What the function (or case) looked like and the exact compiler and flags:

A 181-instruction N64 file loader built by SN64 GCC 2.7.2 (build 0001, ASN64 2.56): it looks a file up in the ROM
archive, reads it into a destination that may be misaligned (an 8-byte-aligned bounce for the body, a 16-byte buffer
for the tail, byte copy loops), and when the data starts with "RNC" copies it to the end of a work area and unpacks it.
Two hang loops (`L: break 1, 7; j L; nop`, word 0x000101CD) follow a failed lookup and a destination too small.
Target registers: the parameter in `$s2`, a copy of it in `$s3` made in the delay slot after the lookup's test, the
pointer's integer value in `$a0` (`move $a0, $s3; and $v0, $a0, $s0; bnel $a0, $v0, ...; addiu $a0, $a0, 7`).

The source change, and the measured result before and after (scores, the judge used):

Isolated judge (fast_judge, the app's judge-worker) on the session's worktree; the app could not spell the
breakpoint at all before this change, so every saved attempt carried two calls to an unknown symbol.

- The breakpoint: ASN64 reads `break N` as the whole 20-bit code (`break 1` assembles to 0x4D there, and it refuses
  `break 1,7`), so `break 1, 7` is `break 1031`. The SN N64 toolchains now carry `consoles/n64/sn64_intrinsics.py`,
  the same macro names spelled for ASN64; `__builtin_mips_debug_break_1_7()` is the new two-field macro (second field 1
  to 7). The saved best with it: 2484 -> 1894 (decomp-repair `mips_break_code` reads both fields now).
- A typed rewrite: 4245; signed pointer compares (`(s32)a < (s32)b`, the target's `slt`) 3595; the RNC header block
  in the saved best's order (`q = D_801BD0A8; q -= len;`, the length as four `+=`, the base in an `s32 base` local so
  `base + 0x122000` is `lui; ori; addu`) 1335; `func_80017000(q + 4, arg1)` with two arguments (its third-argument
  form zero-extended `method` in place: `andi $a2, $a2, 0xff` for the target's `andi $v1, $a2, 0xff`) 1325.
- `p = arg1;` moved above the lookup call: 1325 -> 445 (decomp-repair `param_copy_hoist`). After the test the copy is
  in a block cse starts afresh, so `p` keeps its own pseudo; written after the test it is merged into the parameter.
- The counter `i` (only ever set by the copy loops' `for` headers) holding `(s32)p` for the alignment test and the
  call: 445 -> 210; `i += 7; q = (u8 *)(i & ~7);` for the round-up: 210 -> 0 (decomp-repair `counter_cast_temp`).
  The counter's extra references also flip the four copy loops' counter and cursor registers (`$a0`/`$a1`).

Failed experiments that would otherwise be repeated:

- `u8 method` passed as a third argument, `s32 method` with `(u8)method == 1` or `(method & 0xFF) == 1`: no better than
  the two-argument call.
- One counter per loop (i, j, k, m) instead of one `i`: 445 both ways; the order flips only with the counter's lifetime
  through the address test.
- A separate `s32 addr = (s32)p;` local: copy-propagated away (445), like the inline casts.
- prove_chain from 445 with every family and no judged cap stopped at 300 (`dead_local_stage`): no family offered the
  counter reuse or the in-place add.

What is controlled evidence and what is one function:

The ASN64 encodings are controlled (tests/test_mips_break_code.py compiles `break 1`, `break 1, 7` and `break 9` with
every SN N64 toolchain). The source steps are one function; the cse explanation of the early copy is a hypothesis
from cse.c `make_regs_eqv`, not traced in the dumps.
