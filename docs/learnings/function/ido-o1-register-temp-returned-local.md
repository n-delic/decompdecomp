---
title: IDO -O1: a register temporary copied into a local and returned is the local, returned as int
kind: function
compiler: ido-5.3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: observation
date: 2026-12-16
---

What the function (or case) looked like and the exact compiler and flags:

A 20-instruction N64 table lookup (IDO 5.3, `-O1 -mips1 -G 0`): an early `return 0` when `*arg0 == 0`, two word
locals stored to (`sw $zero, 4($sp)`, `sw $zero, 0($sp)`), a halfword read through a byte index table
(`lh $t0, 4($t9)`), `li $t1, 1; sw $t1, 4($sp); sw $t0, 0($sp)` and `move $v0, $t0`, in an 8-byte frame. The saved
best (27 after many sessions) was m2c's shape in an `s16` function:

```c
register s16 temp_t0;  /* + s32 sp0 (unused), sp4, sp2 */
sp4 = 0; sp2 = 0;
temp_t0 = ((s16 *)arg0)[D_800D2CD0[arg1] + 2];
sp4 = 1;
sp2 = (s32) temp_t0;
return temp_t0;
```

with a `-0x10` frame and the load in `$a2`.

The source change, and the measured result before and after (scores, the judge used):

`fast_judge.py` (the app's judge-worker), confirmed by the app's `compile_and_diff` (matched):

| source | score |
| --- | --- |
| saved best (above) | 27 |
| return type `s32` only | 27 |
| plain form (unused `sp0` dropped) | 48 |
| temporary folded: `sp2 = EXPR; sp4 = 1; return sp2;`, still `s16` | 220 (`lh $v0, 2($sp)`: the narrowing return reloads the halfword) |
| folded and returned as `s32` (two locals) | **0** |
| the same with the unused `s32 sp0;` kept | 24 |
| folded with `sp2 = (s16) (EXPR);` | 0 |

The rule (hypothesis, IDO has no source to read): at -O1 a non-`register` local lives in the frame, and a value
stored into a word local and returned in the next statements is forwarded from the register that holds it
(`move $v0, $t0`), unless the return narrows it, which reloads it from the slot as a halfword. A `register`
temporary costs a register of its own and (with the other locals) a 16-byte frame. Callers read the result as a
word (`callers.py`: `or $s3, $v0, $zero`), so `int` is the prototype.

decomp-repair `register_temp_return_sink` offers the fold, the fold with the return type widened
(`register_temp_return_sink_widen`, from the plain form: 48 -> 0) and with unused locals dropped as well
(`register_temp_return_sink_prune`, from the saved best: 27 -> 0). `prove_chain --families all` found nothing from
either start before it (each edit alone is no better).

Failed experiments that would otherwise be repeated:

Earlier sessions (notes on the function): declaration orders (42-48), `register s32` temp (427), non-`register`
temp (102-122, a `sh` spill), `s32 sp[2]` (997), `return sp0 = EXPR;` (840-850), the comma forms
`sp0 = (sp4 = 1, EXPR)` (840), and `if (sp4 == 0) { ... }` (225).

What is controlled evidence and what is one function:

One function; the scores above are each one compile of it.
