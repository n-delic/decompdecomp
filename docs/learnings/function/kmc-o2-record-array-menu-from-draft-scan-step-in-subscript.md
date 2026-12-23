---
title: KMC GCC 2.7.2 -O2 menu over a record array, typed from the target; a scan loop's step in its subscript
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

A 754-instruction N64 menu handler (KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`, the project's profile) over ten
0x68-byte records (`s32` words at 0x00..0x1C, two `f32[9]` matrices at 0x20 and 0x44): a count-down release loop, a
spawn loop, a per-record update loop, a timed animation loop and a button ladder. Its saved best was m2c's draft compiled
as it stood (34005 after 96 attempts by four agents): one `char[]` symbol per field, byte offsets stepped by 0x68 beside a
counter, and cursors based off a neighbouring field's symbol (`D_X + 0x20 - 0x1C` for the record's word at 4). The
target's `addiu $v0, %lo(base + 0x20); addiu $s3, $v0, 0x390` bases are loop.c givs from `rec[i].field` subscripts.

The source change, and the measured result before and after (scores, the judge used):

Scores from `fast_judge.py` (the app's judge), the first and last confirmed by `compile_and_diff`.

| edit | score |
| --- | --- |
| m2c draft | 34005 |
| written from the target: `extern Rec D[10]`, every loop a `for` on `D[i].field` | 6190 (app) |
| the release loop tests the word at 0x14, not 0x1C (a misread in the first write) | 6045 |
| a scan loop's step in its only subscript: `j = 0; while (G == 0 && j < 10) { if (D[j++].state >= 2) { G = 1; } }` | 5865 |
| `setObjectPos(D[i].obj1, ..); copyMatrix3x3(M, D[i].mtxA);` written at the end of both arms (cross-jumped back into one tail, and the `lh 2($s4)` giv appears) | 3775 |
| `if (A && B) d = -1; else if (C && E) d = -1; else d = 1;` as one `if ((A && B) \|\| (C && E))` | 2250 |
| three adjacent `f32` globals as one record `Vec3f P` (`P.y -= 25.0f` then stays after the zero stores to the array: a fixed in-struct reference may alias a varying one) and a statement after an `if`/`else` written in both arms (each arm then loads its operand before its stores) | 0 (app: matched) |

Each of the last five undone alone: 180, 1550, 1525, 1470, 780. From those sources the library already had four:
`block_tail_into_if_arms` (1550 -> 0, 780 -> 0), `else_block_dup_arm_or` (1525 -> 0), `scalar_extern_run_array` (1470 -> 0,
as `f32 P[3]`). The scan loop had no family (`prove_chain --families all`, 400 judged): decomp-repair rule
`for_step_into_tested_subscript` (#5032). Why it matters: loop.c inserts the reduced givs' steps just before the biv's
increment, so a `for` header's step leaves them after the `if`'s join, where neither the scheduler nor reorg can lift them;
in the subscript they sit before the test's branch, as the target has (`addiu $a1, 0x68` before the `slti`, `addiu $a2, 1`
in the `bnez` slot).

The draft-to-records step itself has no library path (`field_cursors_record_array`, `strided_char_record_array` give no
child): repair request 1798033770-e070.

Failed experiments that would otherwise be repeated:

- The earlier agent's note proposed a `char *base = D_X + 0x20` local with `base + 0x390` sums; the target's bases are givs,
  so cursors in any spelling keep the offsets folded into the symbols. Write subscripts and let loop.c make them.
- The direction test as an `else if` chain: GCC if-converts the last arm (`xori; sltiu; negu; ori`) and reloads the field;
  the `||` form keeps the branches and one load.

What is controlled evidence and what is one function:

One function. The scores are measured; the loop.c and aliasing explanations are hypotheses consistent with the dumps' order,
not read from the compiler's source this time.
