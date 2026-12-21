---
title: Two 0x800-byte block moves: a byte record, and one source pointer local reused by both copies (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

A 131-instruction N64 asset loader, `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2` (the function's own profile, unchanged).
It looks up two assets by name and copies 0x800 bytes from each one's data pointer (the word at `+0x18` of the result)
into a global buffer. Each copy is GCC's inline block move: `or $v0, src, dst; andi $v0, $v0, 3; beqz`, then a loop of
`lwl`/`lwr` + `sw` four words at a time, a `j` over the aligned loop of `lw`/`sw`, both ending on `bne src, end`. Only
the first copy has `move $a2, $v1` in the `beqz` delay slot and `addiu $t0, $v1, 0x800` in both arms: the loaded data
pointer stays in `$v1` and the block move works on a copy of it.

The source change, and the measured result before and after (scores, the judge used):

The saved best (score 5) wrote both loops out by hand through `typedef struct { s32 w[4]; } Blk16;` and a packed
`UBlk16`, with the alignment test as an `if`/`else`. Its one differing row was `addiu $t0, $v1, 0x800` (ours `$a2`).
The game wrote two struct assignments of a byte record, both sources read through one pointer local assigned twice:

```c
typedef struct { u8 b[0x800]; } Blk800;
extern Blk800 D_8016D930, D_800F7820;
    Blk800 *data;
    data = *(Blk800 **)((char *)findAssetByName(&A, &sp18, group, group, 1) + 0x18);
    D_8016D930 = *data;
    data = *(Blk800 **)((char *)findAssetByName(&B, &sp18, group, group, 1) + 0x18);
    D_800F7820 = *data;
```

Scores from `fast_judge.py` (the app's judge), confirmed by the app's `compile_and_diff` at 0:

| source | score |
| --- | --- |
| saved best, hand-expanded loops (`Blk16` / packed `UBlk16`) | 5 |
| struct assignment of a word record (`s32 w[0x200]`) | 5010 |
| byte record, each source as its own expression | 225 |
| byte record, the first source in a local, the second an expression | 225 |
| byte record, two separate source locals (`Blk800 *` or `s32` with casts) | 225 |
| byte record, one source local reused by both copies | 0 |

The record must be a byte record: a word-aligned one lets GCC prove alignment and drop the run-time test and the
`lwl`/`lwr` arm (5010). With a byte record the second copy is exact at once; the first copy's source pointer is folded
into the block move's own address register unless the pointer is a variable with two sets. One local assigned twice is
a multi-set pseudo that keeps its own register across the first move, which is the target's `move $a2, $v1`
(hypothesis for the mechanism: not traced in the dumps; the judge decides).

From the 225 state with two `s32` source locals, decomp-repair's `disjoint_local_merge` reaches 0 in one step. The gap is
before that: `block_move_struct_assign` gives no child on this function's valid-mode m2c draft (the unaligned arm's
`M2C_FIELD(..., M2C_UNK *, ...)` stores, the second copy's fourth word staged in a scratch local, an inline loop bound
with the source named in the alignment test, cursors passed as stray call arguments afterwards) nor on the saved best's
16-byte chunk-struct loops. Repair request 1797893676-a2d0 asks for both.

Failed experiments that would otherwise be repeated:

- A word record (`s32 w[0x200]`, or `s32` externs for the destinations): no alignment test at all, 5010.
- Naming the source pointer in a local for only one copy, or a local per copy: 225 each. Only the shared local works.

What is controlled evidence and what is one function:

One function, judged exact by the app. The 225 -> 0 step (two source locals merged into one) is controlled: the merged
and unmerged sources differ only in that, and `disjoint_local_merge` reproduces it from the unmerged one.
