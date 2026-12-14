---
title: SN 2.8.1 table clear wants the fill literal and the table base in entry-side locals
kind: function
compiler: sn-n64-281 -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: observation
date: 2026-12-14
---

What the function (or case) looked like and the exact compiler and flags:

A 40-instruction N64 clear routine (SN GCC 2.8.1, the function's own profile above) that zeroes two halfword
globals, fills a 62-word table with 1 in a counted-down `do { } while`, clears a 4 x 62 halfword table row by row
(an outer loop the compiler leaves unrotated: `slti; beqz` at the top, `j` back), and clears a 23-byte table. The
target opens with `li $a1, 1` before anything else and puts `move $a1, $a2` (row offset = row counter) after the
halfword table's `lui/addiu`.

The source change, and the measured result before and after (scores, the judge used):

`fast_judge.py` (the app's judge-worker), confirmed by the app's `compile_and_diff`:
1. m2c's `*((off + j * 2) + D_8009C240) = 0;` through `char[]` written `*(s16 *)(...)`: 320 -> 120.
2. The fill literal held in a local set as the body's first statement (`one = 1;` ... `*(s32 *)p = one;`) and the
   search's `do { ... } while (0);` fence around the global stores opened: 120 -> 60 (each alone: 120 and 280).
3. The table read into an **integer** local between the two counter initialisations
   (`row = 0; base = (s32)D_8009C240; off = 0;`, store `*(s16 *)((off + j * 2) + base) = 0;`): 60 -> 0.
   A `char *` or `u8 *` local there gave 5 (`addu $v0, $a3, $v1` where the target has `addu $v0, $v1, $a3`).
   Hypothesis (not checked in the compiler source): an integer base stays the second PLUS operand where a pointer
   operand is canonicalised first.

decomp-repair `loop_entry_invariant_locals` emits all three as one child (first) and the subsets; its first child
from the saved best judged 0.

Failed experiments that would otherwise be repeated:

- A clean `for (i...)` rewrite like the matched neighbour func_8003F798 (s32 counters): 580; s16 counters: 5615. The
  compiler reverses/rotates those loops; the target's outer loop is not rotated, so keep m2c's
  `for (;;) { j = 0; if (row < 4) { ...; continue; } break; }` shape.
- Under KMC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`: 1255. SN is right here.
- `off = row`, `off = row = 0`, `off = row * 0x7C`, fencing either init: 60-225. The base local alone (pointer, shared
  with the byte loop's cursor): 55.
- prove_chain `--families all` from the 120 state: no improving child in 400.

What is controlled evidence and what is one function:

One function. The score of each step is measured; the operand-order explanation is a hypothesis.
