---
title: IDO -O1 __ll_mul and __ull_div after a u64 call are one scaled expression, not m2c's halves
kind: function
compiler: IDO 5.3 -O1 -mips1 -G 0
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 312-instruction N64 save-record checker, IDO 5.3 `-O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul`. Twice it
turns a time into nanoseconds: `jal osGetTime`, `sw $v0`/`sw $v1` and reloads, `jal __ll_mul` with `0, 0x40`, the same
store and reload, `jal __ull_div` with `0, 3`, and `move $tN, $v1` before the store. The second one adds three words
first: `sltu` carries, with `sra 31` high halves for two of them and `addiu $t8, $zero, 0` for the third. The saved best
kept m2c's halves (`sp18`, `sp1C`, `sp20`) as locals and had a 0x40 frame where the target has 0x30. Notes from
earlier sessions said to fix the frame first; the frame was wrong because of those locals.

The source change, and the measured result before and after (scores, the judge used):

```c
rec->nsec = osGetTime() * 64 / 3;                                              /* OS_CYCLES_TO_NSEC */
rec->nsec = (osGetTime() + D_80000300 + D_8000030C + rec->checksum) * 64 / 3;  /* two s32, one u32 */
```

The operand's extension names its type: `sra 31` is a signed word, a zero high half an unsigned one. The spilled pairs
at `0x18` and `0x20($sp)` are the compiler's own; the only local is the record pointer at `0x2C($sp)`.

Typed records written from the target's assembly judged 0 at the first compile (also the app's `compile_and_diff`). The
same result from the saved best, one named edit at a time with `fast_judge.py`:

| step | decomp-repair rule | score |
|---|---|---|
| saved best | | 4307 |
| both quotients as expressions (the first alone 3574, the second alone 3238) | `ido_int64_split_scaled_quotient` | 1142 |
| the unread halves' declarations dropped | `unread_stack_scalars_drop` (extended) | 1051 |
| `extern u8 X[]` read as `*(u32 *) X` declared as the word it is | `byte_array_extern_word_scalar` | 1 |
| the first block's pointer copy is the outer pointer | `block_pointer_copy_as_outer_local` | 0 |

What failed on the way, with its measured result:

- `*(u32 *) &X` on the scalar extern: 1051, no better than the array. Only the scalar's own name folds into
  `lw $t8, %lo(X)($t8)`; a cast address is built first (`lui; addiu; lw 0`).
- The pointer copy alone on the saved best: 4436, worse. It pays off only as the last step.
- `64LL / 3LL` instead of `64 / 3`: the same scores.

Whether this is one function's match or a controlled result:

One function's match; the four rules (decomp-repair #4283) reach it from the saved best.
