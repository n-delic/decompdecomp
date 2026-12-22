---
title: An lwl/lwr four-word loop behind an alignment test is a record assignment of char arrays
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 61-instruction N64 function (KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2`) that looks up an asset record, reads the
pointer at `+0x14` of the result and copies 0x200 bytes from it into a global, then makes two calls. The target is GCC's
block move (movstrsi) for a record with no alignment: `or $v0, src, dst; andi 3; beqz`, one loop of `lwl`/`lwr` and
`swl`/`swr` four words a pass, a second loop of plain `lw`/`sw`, both ending `addiu 0x10; bne src, end`. m2c's draft
writes that as two staged cursor loops; the saved best (4255) kept one of them on typed `s32 *` cursors
(`v = src[3]; dst[0] = src[0]; ... dst[3] = v; src += 4; dst += 4; } while (src != end);`) and passed `v`, `src` and
`dst` to the next call as stray arguments.

The source change, and the measured result before and after (scores, the judge used):

The game wrote one struct assignment of a record whose members are bytes, like a matched neighbour that copies 0x800-byte
records (`typedef struct { u8 b[0x800]; } Blk800; D = *data;`):

```c
typedef struct { u8 b[0x200]; } Blk200;
extern Blk200 D_80141BC8;
D_80141BC8 = **(Blk200 **)((char *)lookup(&D_800D87E0, &sp18, 0, (s8)(gBankIndex - 1), 1) + 0x14);
next(1);
```

0 at the first compile (app judge, fast_judge.py first). A record of `s32` words gives only the aligned loop. In steps
from the saved best: the loop as the record assignment (decomp-repair rule
`staged_subscript_word_loop_unaligned_record_copy`, #4490) 4255 -> 1441, then `call_arity` dropping the stray call
arguments 0.

Failed experiments that would otherwise be repeated:

- Keeping the cursors' final values after the assignment (`v = src[0x7F]; src += 0x80; dst += 0x80;`), which is what a
  faithful rewrite of the loop does while the call still reads them: 1675, and 335 once `call_arity` dropped the
  arguments. The dead steps keep `src` and `dst` live across the block move, so GCC copies them into other registers
  (two extra `move`s, one extra `addiu`). No library family removes dead local steps there; `prove_chain --families all
  --max-judged 0` stalled at 335.
- `prove_chain --families all` from the saved best: 2480 (array_triple_struct_copy, call_arity, local_weight_ladder,
  goto_loop_weight_fence), nowhere near.

What is controlled evidence and what is one function:

One function. The rule's control (the matched source, no loop) gives no child.
