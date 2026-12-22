---
title: IDO -O2 offset fields relocated to pointers in nested loops are stored first and read back, the count local read before
kind: function
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 37-instruction N64 leaf that turns a loaded sprite bank's offsets into pointers: groups, each group's sequences, each
sequence's entries up to its last id, every offset becoming `offset + base + 0x20` in place. The saved best stood at 5300
under the range's `-O1 -mips1`; the same C is 1105 under `-O2 -mips2`. The rows that stay are register rows: the target adds
in a temporary (`addu $t5, $t4, $a0; addiu $t1, $t5, 0x20; sw $t1`) where ours builds the sum in the pointer's own register
(`addu $t1, $t4, $a0; addiu $t1, $t1, 0x20`), so every later `$tN` is one round off.

The source change, and the measured result before and after (scores, the judge used):

`fast_judge.py`, then the app: 0 under `-O2 -mips2`. The field is stored first and the pointer read back from it:

```c
v = FIELD + base + 0x20;          FIELD = FIELD + base + 0x20;
n += 1;                     ->    n += 1;
FIELD = v;                        v = FIELD;
```

| from | edit | score |
|---|---|---|
| closest saved attempt (outer two already stored first) | the innermost as above | 45 -> 0 |
| older saved best | `goto_backward_loop`, `narrow_widening` | 1105 -> 705 -> 360 |
| | all three fields stored first | 300 |
| | `statement_slide` (the counter's `= 0` below the pointer) | 0 |

Written from the assembly on typed records (`for (i = 0; i < n; i++, g++)`, a `while (1)` with a `break` for the id scan):

| edit | score |
|---|---|
| counts read in the loop tests (`i < bank->count`) | 1740 |
| counts in locals, read after the relocation | 85 |
| counts in locals, read before it | 0 |

decomp-repair: rule `relocated_field_store_then_read` (#4288).

Failed experiments that would otherwise be repeated:

- The typed source with the counts in the loop tests under `-O2 -mips1`: 2725.
- `field_transfer_readback`, `stored_sum_readback` and `stored_expression_field_reread` make no child for this shape; 400
  judged children of the whole library left the 45 where it was.

What is controlled evidence and what is one function:

One function, exact bytes. The store-first form against the local-first form was measured on otherwise identical source
(45 against 0). That uopt gives the stored sum a value of its own is a hypothesis.
